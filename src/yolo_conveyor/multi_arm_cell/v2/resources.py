"""Part-specific, fresh, single-use buffer permissions."""

from dataclasses import dataclass

from ..ownership import Buffer, Permit, TransferFault


class Resources:
    """All-or-nothing acquisition. Time alone never clears an occupied zone."""

    def __init__(self):
        self.holders = {}

    def acquire(self, arm, requested):
        keys = sorted(set(requested))
        if any(key in self.holders for key in keys):
            return False
        self.holders.update(dict.fromkeys(keys, arm))
        return True

    def release(self, arm, keys):
        if any(self.holders.get(key) != arm for key in keys):
            raise TransferFault(f"{arm}: releasing unowned resource")
        for key in keys:
            del self.holders[key]

    def owned(self, arm):
        return [key for key, holder in self.holders.items() if holder == arm]


@dataclass(frozen=True)
class Ticket:
    permit: Permit
    token: str
    revision: str


class Slot(Buffer):
    def __init__(self, name, sender, receiver):
        super().__init__(name, sender, receiver)
        self.ticket = None
        self.token = None
        self.revision = None

    def book(self, arm, job, token, revision):
        self.reserve(arm, job)
        self.token = token
        self.revision = revision

    def ready(self, job, *, supported, clear, now):
        if not self.lease or self.lease.job != job:
            raise TransferFault(f"{self.name}: wrong sender job")
        self.placed(self.lease, supported=supported, clear=clear, now=now)

    def authorize(self, job, token, revision, frames, observed, now):
        if (not self.lease or self.lease.job != job or self.token != token
                or self.revision != revision):
            raise TransferFault(f"{self.name}: part token or recipe mismatch")
        permit = self.issue(self.lease, frames, observed_at=observed, now=now)
        self.ticket = Ticket(permit, token, revision)
        return self.ticket

    def consume(self, ticket, arm, job, token, revision, now):
        if (ticket is None or ticket != self.ticket or ticket.token != token
                or ticket.revision != revision or ticket.permit.lease.job != job):
            raise TransferFault(f"{self.name}: invalid ticket")
        self.claim(ticket.permit, arm, now=now)
        self.ticket = None

    def vacate(self, job, *, held, clear):
        if not self.lease or self.lease.job != job:
            raise TransferFault(f"{self.name}: wrong receiver job")
        self.picked(self.lease, held=held, clear=clear)
        self.token = None
        self.revision = None
