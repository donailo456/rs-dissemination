"""Discrete-event simulator for one-message dissemination in a logical network."""

from __future__ import annotations

import argparse
import csv
import heapq
import json
import random
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Iterable, Iterator


ALGORITHMS = ("unicast", "multicast", "broadcast", "push", "push-pull", "adaptive-push")
GOSSIP = ALGORITHMS[3:]
LABELS = {
    "unicast": "Unicast",
    "multicast": "Multicast",
    "broadcast": "Broadcast",
    "push": "Gossip push",
    "push-pull": "Gossip push–pull",
    "adaptive-push": "Gossip с ростом fan-out",
}
SOURCE = 0


@dataclass(frozen=True)
class Config:
    algorithm: str
    nodes: int = 128
    loss: float = 0
    failure: float = 0
    horizon_ms: int = 1200
    delay_min_ms: int = 5
    delay_max_ms: int = 15
    send_interval_ms: int = 1
    group_size: int = 16
    round_ms: int = 20
    fanout: int = 3
    ramp_round: int = 4

    def __post_init__(self) -> None:
        if self.algorithm not in ALGORITHMS:
            raise ValueError("Неизвестный алгоритм")
        if self.nodes < 2 or not 0 <= self.loss <= 1 or not 0 <= self.failure <= 1:
            raise ValueError("Нужно ≥ 2 узлов и вероятности в диапазоне [0, 1]")
        if not 1 <= self.delay_min_ms <= self.delay_max_ms:
            raise ValueError("Диапазон задержек должен быть положительным и упорядоченным")
        if min(self.horizon_ms, self.send_interval_ms, self.group_size,
               self.round_ms, self.fanout, self.ramp_round) < 1:
            raise ValueError("Интервалы, размер группы, fan-out и номер раунда должны быть ≥ 1")


@dataclass
class Node:
    alive: bool = True
    first_receive_ms: int | None = None

    @property
    def informed(self) -> bool:
        return self.first_receive_ms is not None


@dataclass
class Counters:
    send_calls: int = 0
    data_copies: int = 0
    pull_copies: int = 0
    lost_copies: int = 0
    copies_to_failed: int = 0
    delivered_data: int = 0
    delivered_pulls: int = 0
    duplicate_data: int = 0

    @property
    def copies(self) -> int:
        return self.data_copies + self.pull_copies

    @property
    def pending_copies(self) -> int:
        return (self.copies - self.lost_copies - self.copies_to_failed
                - self.delivered_data - self.delivered_pulls)


@dataclass(order=True, frozen=True)
class Packet:
    arrival_ms: int
    sequence: int
    sender: int = field(compare=False)
    receiver: int = field(compare=False)
    carries_message: bool = field(compare=False)


@dataclass
class Result:
    config: Config
    seed: int
    failed: list[int]
    first_receive_ms: list[int | None]
    coverage_trace: list[tuple[int, int]]
    counters: Counters
    t50_ms: int | None
    t95_ms: int | None
    t100_ms: int | None

    @property
    def live(self) -> int:
        return self.config.nodes - len(self.failed)

    def row(self) -> dict:
        informed = self.coverage_trace[-1][1]
        return {
            **asdict(self.config), "seed": self.seed,
            "failed_nodes": len(self.failed), "live_nodes": self.live,
            "informed": informed, "coverage": informed / self.live,
            "coverage_configured": informed / self.config.nodes,
            "t50_ms": self.t50_ms, "t95_ms": self.t95_ms, "t100_ms": self.t100_ms,
            **asdict(self.counters),
            "copies": self.counters.copies, "pending_copies": self.counters.pending_copies,
        }


class Network:
    def __init__(self, config: Config, seed: int) -> None:
        self.config = config
        self.seed = seed
        streams = random.Random(seed)
        # Separate streams keep failures independent from the choices of peers and paths.
        failure_rng = random.Random(streams.getrandbits(64))
        self.loss_rng = random.Random(streams.getrandbits(64))
        self.delay_rng = random.Random(streams.getrandbits(64))
        self.peer_rng = random.Random(streams.getrandbits(64))
        candidates = list(range(1, config.nodes))
        failure_rng.shuffle(candidates)
        failed_count = int(config.failure * (config.nodes - 1) + 0.5)
        self.failed = sorted(candidates[:failed_count])
        self.nodes = [Node() for _ in range(config.nodes)]
        for index in self.failed:
            self.nodes[index].alive = False
        self.nodes[SOURCE].first_receive_ms = 0
        self.live_ids = [index for index, node in enumerate(self.nodes) if node.alive]
        self.informed = 1
        self.trace = [(0, self.informed)]
        self.events: list[Packet] = []
        self.counters = Counters()

    def send(self, time_ms: int, sender: int, receivers: Iterable[int],
             carries_message: bool = True) -> None:
        self.counters.send_calls += 1
        for receiver in receivers:
            if carries_message:
                self.counters.data_copies += 1
            else:
                self.counters.pull_copies += 1
            if not self.nodes[receiver].alive:
                self.counters.copies_to_failed += 1
            elif self.loss_rng.random() < self.config.loss:
                self.counters.lost_copies += 1
            else:
                delay = self.delay_rng.randint(self.config.delay_min_ms, self.config.delay_max_ms)
                heapq.heappush(self.events, Packet(time_ms + delay, self.counters.copies,
                                                   sender, receiver, carries_message))

    def receive(self, packet: Packet) -> tuple[int, int] | None:
        node = self.nodes[packet.receiver]
        if not packet.carries_message:
            self.counters.delivered_pulls += 1
            if node.informed:
                return packet.receiver, packet.sender
        else:
            self.counters.delivered_data += 1
            if node.informed:
                self.counters.duplicate_data += 1
            else:
                node.first_receive_ms = packet.arrival_ms
                self.informed += 1
                self.trace.append((packet.arrival_ms, self.informed))
        return None

    def direct_groups(self) -> Iterator[range]:
        size = {"unicast": 1, "multicast": self.config.group_size,
                "broadcast": self.config.nodes - 1}[self.config.algorithm]
        for first in range(1, self.config.nodes, size):
            yield range(first, min(first + size, self.config.nodes))

    def gossip_round(self, time_ms: int) -> None:
        config = self.config
        fanout = config.fanout
        if config.algorithm == "adaptive-push" and time_ms // config.round_ms >= config.ramp_round:
            fanout *= 2
        others = range(config.nodes - 1)
        for sender in self.live_ids:
            carries_message = self.nodes[sender].informed
            if not carries_message and config.algorithm != "push-pull":
                continue
            contact_count = min(fanout, len(others)) if carries_message else 1
            for peer in self.peer_rng.sample(others, contact_count):
                receiver = peer if peer < sender else peer + 1
                self.send(time_ms, sender, (receiver,), carries_message)

    def run(self) -> Result:
        config = self.config
        gossip = config.algorithm in GOSSIP
        groups = None if gossip else self.direct_groups()
        next_group = next(groups, None) if groups is not None else None
        next_step = 0
        end = config.horizon_ms + 1

        while self.informed < len(self.live_ids):
            next_arrival = self.events[0].arrival_ms if self.events else end
            time_ms = min(next_arrival, next_step)
            if time_ms >= end:
                break

            # Deliver packets first, then act on the state at this timestamp.
            replies = []
            while self.events and self.events[0].arrival_ms == time_ms:
                reply = self.receive(heapq.heappop(self.events))
                if reply is not None:
                    replies.append(reply)
            if self.informed == len(self.live_ids) or time_ms == config.horizon_ms:
                break
            for sender, receiver in replies:
                self.send(time_ms, sender, (receiver,))

            if time_ms == next_step:
                if gossip:
                    self.gossip_round(time_ms)
                    next_step += config.round_ms
                elif next_group is not None:
                    self.send(time_ms, SOURCE, next_group)
                    next_group = next(groups, None)
                    next_step += config.send_interval_ms
                else:
                    next_step = end

        return Result(
            config, self.seed, self.failed, [node.first_receive_ms for node in self.nodes],
            self.trace, self.counters, *(self.threshold_time(percent) for percent in (50, 95, 100))
        )

    def threshold_time(self, percent: int) -> int | None:
        target = (percent * len(self.live_ids) + 99) // 100
        return self.trace[target - 1][0] if target <= self.informed else None


def simulate(config: Config, seed: int) -> Result:
    return Network(config, seed).run()


def main() -> None:
    parser = argparse.ArgumentParser(description="Один прогон распространения сообщения")
    parser.add_argument("algorithm", choices=ALGORITHMS)
    for option, kind, default in (
        ("nodes", int, 128), ("seed", int, 42), ("loss", float, 0),
        ("failure", float, 0), ("horizon-ms", int, 1200), ("delay-min-ms", int, 5),
        ("delay-max-ms", int, 15), ("send-interval-ms", int, 1), ("group-size", int, 16),
        ("round-ms", int, 20), ("fanout", int, 3), ("ramp-round", int, 4),
    ):
        parser.add_argument("--" + option, type=kind, default=default)
    parser.add_argument("--trace", type=Path, help="CSV с динамикой охвата")
    args = vars(parser.parse_args())
    seed, trace_path = args.pop("seed"), args.pop("trace")
    try:
        result = simulate(Config(**args), seed)
    except ValueError as error:
        parser.error(str(error))
    print(json.dumps({**result.row(), "failed_ids": result.failed}, ensure_ascii=False, indent=2))
    if trace_path:
        with trace_path.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.writer(handle)
            writer.writerow(["time_ms", "informed_live", "coverage"])
            for time_ms, informed in result.coverage_trace:
                writer.writerow([time_ms, informed, informed / result.live])


if __name__ == "__main__":
    main()
