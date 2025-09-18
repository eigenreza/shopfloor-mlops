"""Maps the recorded dataset onto today's clock.

replay time = dataset time + fixed offset, where the offset puts the dataset's go-live
point (1 May 2020) at the platform's go-live instant. When the recording ends, the replay
starts again from the go-live point and the cycle number goes up by one.
Dataset timestamps are naive; they are treated as UTC wall-clock values for the mapping.
"""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd


@dataclass(frozen=True)
class ReplayPosition:
    dataset_time: pd.Timestamp
    cycle: int

    @property
    def label(self) -> str:
        return "Replay" if self.cycle == 1 else f"Replay cycle {self.cycle}"


@dataclass(frozen=True)
class ReplayClock:
    go_live: pd.Timestamp
    dataset_start: pd.Timestamp
    dataset_end: pd.Timestamp

    def __post_init__(self):
        if self.go_live.tzinfo is None:
            raise ValueError("go_live must be timezone-aware")
        if self.dataset_end <= self.dataset_start:
            raise ValueError("dataset_end must be after dataset_start")

    @property
    def span(self) -> pd.Timedelta:
        return self.dataset_end - self.dataset_start

    def position(self, when: pd.Timestamp) -> ReplayPosition:
        elapsed = when - self.go_live
        if elapsed < pd.Timedelta(0):
            raise ValueError("time is before go-live")
        cycles, rest = divmod(elapsed, self.span)
        return ReplayPosition(self.dataset_start + rest, int(cycles) + 1)

    def replay_time(self, dataset_time: pd.Timestamp, cycle: int = 1) -> pd.Timestamp:
        return self.go_live + (cycle - 1) * self.span + (dataset_time - self.dataset_start)

    def dataset_windows(self, start: pd.Timestamp, end: pd.Timestamp
                        ) -> list[tuple[int, pd.Timestamp, pd.Timestamp]]:
        """Split the replay interval [start, end) into dataset intervals per cycle."""
        out = []
        cur = start
        while cur < end:
            pos = self.position(cur)
            cycle_end = self.replay_time(self.dataset_end, pos.cycle)
            seg_end = min(end, cycle_end)
            out.append((pos.cycle, pos.dataset_time,
                        pos.dataset_time + (seg_end - cur)))
            cur = seg_end
        return out
