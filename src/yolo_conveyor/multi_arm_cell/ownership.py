"""Exclusive two-arm buffers with epoch-bound, one-use handoff permits."""

import math
from dataclasses import dataclass


class TransferFault(ValueError):
    pass


@dataclass(frozen=True)
class Lease:
    slot: str
    epoch: int
    job: str


@dataclass(frozen=True)
class Permit:
    lease: Lease
    frame_ids: tuple[int, ...]
    observed_at: float
    expires_at: float


class Buffer:
    def __init__(self, name, sender, receiver, ttl=2.0):
        self.name, self.sender, self.receiver = name, sender, receiver
        self.ttl = ttl
        self.state = "EMPTY"
        self.epoch = 0
        self.lease = None
        self.permit = None
        self.placed_at = None
        self.last_frame = -1

    def reserve(self, arm, job):
        if arm != self.sender or self.state != "EMPTY":
            raise TransferFault(f"{self.name} unavailable to {arm}")
        self.epoch += 1
        self.lease = Lease(self.name, self.epoch, job)
        self.state = "RESERVED"
        return self.lease

    def placed(self, lease, *, supported, clear, now):
        if (lease is None or lease != self.lease or self.state != "RESERVED"
                or not (supported and clear and math.isfinite(now))):
            raise TransferFault(f"{self.name}: placement or safe exit unconfirmed")
        self.placed_at = now
        self.state = "READY"

    def issue(self, lease, frames, *, observed_at, now):
        frames = tuple(frames)
        if (lease is None or lease != self.lease or self.state != "READY"
                or not self.placed_at < observed_at <= now < observed_at + self.ttl
                or len(frames) < 3 or tuple(sorted(set(frames))) != frames
                or frames[0] <= self.last_frame):
            raise TransferFault(f"{self.name}: stale or invalid handoff evidence")
        self.last_frame = frames[-1]
        self.permit = Permit(lease, frames, observed_at, observed_at + self.ttl)
        return self.permit

    def claim(self, permit, arm, *, now):
        if (arm != self.receiver or self.state != "READY" or permit is None
                or permit != self.permit or not permit.observed_at <= now < permit.expires_at):
            raise TransferFault(f"{self.name}: handoff permit unavailable to {arm}")
        self.permit = None
        self.state = "CLAIMED"

    def picked(self, lease, *, held, clear):
        if lease is None or lease != self.lease or self.state != "CLAIMED" or not (held and clear):
            raise TransferFault(f"{self.name}: pickup or safe exit unconfirmed")
        self.lease = None
        self.state = "EMPTY"
