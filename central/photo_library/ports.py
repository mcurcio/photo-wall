"""What depends on the photo library store (roadmap 4; run ledger .claude/runs/photo-4.md): one
plain method per question, never a generic apply. central/infra/photo_library_store.py implements
the operator and worker sides over PostgreSQL (slices C1, C2); the routes depend only on the
operator protocols, the media worker only on `LibraryWorkerStore`, coordination only on
`ScenePoolReader` (through central.media_ports.CoordinationMedia).

Every time compared here is the database's (G11). Fences are numbers the database hands out
(contact numbers, check numbers), never clock comparisons across processes.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from typing import Any, Literal, Protocol

from pydantic import Field, SecretStr

from central.actor import Actor
from central.house_time.model import IanaZone
from central.installation_models import FrameOutput
from central.photo_library.model import (
    AlbumRef,
    AssetRevision,
    CheckMark,
    ConnectionRef,
    ConnectionSecret,
    ContactResult,
    ContactTicket,
    CopySize,
    Count,
    DraftRef,
    LibraryAlbum,
    LibraryPerson,
    LibraryRef,
    LibraryTag,
    ListKind,
    MeasurableCopy,
    MeasuredCopy,
    PersonRef,
    Place,
    PoolCursor,
    PoolEntry,
    PoolKey,
    PoolMember,
    PoolThumbnail,
    SourceProblem,
    SourceQuery,
    SourceRef,
    TagRef,
)
from central.photo_library.views import (
    ConnectionWrite,
    LibraryConnectionView,
    ListAnswer,
    PhotoFacts,
    SourcePoolView,
)
from central.wall_plan.order import LineQuery, ShapeBounds, SourceLine
from contracts.models import Instant, Model


class LibraryRefused(Exception):
    """A refusal the routes answer as {"error": code} with `status`:
    connection_unknown 404, sources_use_connection 409, invalid_url 422, key_required 422,
    connection_name_exists 409, draft_unknown 404, source_unknown 404, cursor_invalid 422,
    source_name_exists 409, source_revision_conflict 409, invalid_source_name 422,
    connection_managed 409 (the deployment sets that connection: ManagedConnectionCommands)."""

    def __init__(self, code: str, status: int) -> None:
        super().__init__(code)
        self.code = code
        self.status = status


# --- Operator side (routes) --------------------------------------------------------------------


class PhotoLibraryQueries(Protocol):
    def connections(self) -> tuple[LibraryConnectionView, ...]:
        """Every connection, by name; cut-over rows (C12) included."""
        ...

    def albums(self, connection_ref: ConnectionRef, q: str, limit: int) -> ListAnswer[LibraryAlbum]:
        """Albums whose name starts with `q` first, then those containing it (casefolded, NFKC).
        LibraryRefused("connection_unknown", 404)."""
        ...

    def albums_by_id(self, connection_ref: ConnectionRef,
                     ids: tuple[AlbumRef, ...]) -> ListAnswer[LibraryAlbum]:
        """Exactly these albums; `absent` names ids a current, complete list lacks."""
        ...

    def people(self, connection_ref: ConnectionRef, q: str, limit: int) -> ListAnswer[LibraryPerson]:
        """Named people, matched as `albums`."""
        ...

    def people_by_id(self, connection_ref: ConnectionRef,
                     ids: tuple[PersonRef, ...]) -> ListAnswer[LibraryPerson]:
        ...

    def places(self, connection_ref: ConnectionRef, q: str, limit: int) -> ListAnswer[Place]:
        """Places whose city, state or country matches `q`, as `albums`."""
        ...

    def tags(self, connection_ref: ConnectionRef, q: str, limit: int) -> ListAnswer[LibraryTag]:
        """GET /v1/operator/library/tags, now from the generalised list store."""
        ...

    def tags_by_id(self, connection_ref: ConnectionRef,
                   ids: tuple[TagRef, ...]) -> ListAnswer[LibraryTag]:
        ...

    def photo_facts(self, asset_id: str) -> PhotoFacts:
        """GET /v1/operator/library/photos/{asset_id} (follow-ups 2026-10-11, slice A3): one
        photo of a wanted pool, its original file and Immich's copies. LibraryRefused
        ("photo_not_found", 404) for an id no wanted pool row selects (the thumbnail route's
        rule: only such an id may be referenced)."""
        ...


class PhotoLibraryCommands(Protocol):
    def add_connection(self, write: ConnectionWrite, *, by: Actor) -> ConnectionRef:
        """Store a new connection (key write-only) and queue its check in the same transaction.
        LibraryRefused("invalid_url", 422), ("key_required", 422)."""
        ...

    def change_connection(self, connection_ref: ConnectionRef, write: ConnectionWrite, *,
                          by: Actor) -> None:
        """Rename, re-point or re-key; `write.key` None keeps the key. Queues a check.
        The bound Immich user stays (a key for another user reads Needs a look, other_user).
        LibraryRefused("connection_unknown", 404), ("invalid_url", 422), ("connection_managed",
        409) for the connection the deployment sets."""
        ...

    def remove_connection(self, connection_ref: ConnectionRef) -> None:
        """Delete the connection, its key, health and lists. Refused while a saved Source or a
        draft uses it: LibraryRefused("sources_use_connection", 409); ("connection_unknown", 404);
        ("connection_managed", 409) for the connection the deployment sets."""
        ...

    def check_connection(self, connection_ref: ConnectionRef) -> None:
        """Check now: queue a contact; the answer lands on the row's health."""
        ...


class Provision(Model):
    """What keeping the managed connection in step did: `created` a new connection, `adopted` an
    existing one (the same key, else the same address, else the oldest one still waiting for its
    first address and key), `updated` its address or key, `renamed` it only (a name that was still
    its ref), or found it `unchanged`."""

    connection_ref: ConnectionRef
    outcome: Literal["created", "adopted", "updated", "renamed", "unchanged"]


class ManagedConnectionCommands(Protocol):
    """The deployment's connection (central/photo_library/provisioning.py), applied at Central's
    start. At most one connection is managed (a unique index); the operator commands refuse to
    change or remove it: LibraryRefused("connection_managed", 409)."""

    def provision_connection(self, url: str, key: SecretStr) -> Provision:
        """Keep the one managed connection at this normalised `url` and `key`. With none managed,
        adopt an existing connection (Provision's order), keeping its Sources and pools, or
        create one named "Immich". It keeps a chosen name; a name that is still the connection's
        ref (the cut-over's `immich-main`) becomes "Immich" ("Immich 2"… when taken), since the
        operator cannot rename a managed connection. A new, adopted or changed connection queues a
        check (a rename alone does not); its bound
        Immich user stays (a key of another user reads Needs a look, other_user, as a changed
        connection does). ("invalid_url", 422)."""
        ...

    def release_managed_connection(self) -> ConnectionRef | None:
        """The deployment no longer sets a connection: the managed one, if any, loses its mark and
        becomes an ordinary connection with its address, key, Sources and pools as they were.
        Returns its ref, or None when none was managed."""
        ...


class PhotoSourceCommands(Protocol):
    def create_draft(self, query: SourceQuery, editing: SourceRef | None, *,
                     by: Actor) -> DraftRef:
        """An unsaved Source whose check starts at once (C8). LibraryRefused
        ("connection_unknown", 404), ("source_unknown", 404) for an unknown `editing`."""
        ...

    def set_draft_query(self, draft: DraftRef, query: SourceQuery, *, by: Actor) -> None:
        """Point the draft at the new query's pool (cleared from the console's view: a different
        pool), queueing its check. ("draft_unknown", 404), ("connection_unknown", 404)."""
        ...

    def save_draft(self, draft: DraftRef, name: str, *, by: Actor) -> SourceRef:
        """Save at any time: the next revision of `editing`'s name (renamed to `name` when it
        differs), or revision 1 of a new name; the pool carries over (same pool key) and Scenes
        using the edited Source move to the new revision (Runtime, as Source edits do today).
        ("draft_unknown", 404), ("source_name_exists", 409), ("source_revision_conflict", 409),
        ("invalid_source_name", 422)."""
        ...

    def check_source(self, source_ref: SourceRef, *, by: Actor) -> None:
        """Check now (#12's button): queue the Source's pool check. ("source_unknown", 404)."""
        ...


class PhotoSourceQueries(Protocol):
    def draft_pool(self, draft: DraftRef, after: PoolCursor | None) -> SourcePoolView:
        """("draft_unknown", 404)."""
        ...

    def source_pool(self, source_ref: SourceRef, after: PoolCursor | None) -> SourcePoolView:
        """("source_unknown", 404)."""
        ...


# --- Media worker side -------------------------------------------------------------------------

JsonObject = dict[str, Any]


class KnownRevision(Model):
    """The revision last recorded for an Immich asset, and the `updatedAt` it was taken at: an
    edited photo's edit list is re-read only when `updatedAt` moved."""

    updated_at: str = Field(max_length=64)
    revision: AssetRevision


class CheckLease(Model):
    """One running check of one pool, handed to the step that continues it."""

    pool_key: PoolKey
    query: SourceQuery
    connection: ConnectionSecret
    check_number: int = Field(ge=1, strict=True)
    started_at: Instant
    zone: IanaZone                       # the house zone: relative dates count on its calendar
    progress: JsonObject | None = None   # the worker's own resume state; None: a fresh check


class CheckStep(Model):
    """One bounded step's result. Rows are added (never removed) as they are confirmed."""

    progress: JsonObject
    marks: tuple[CheckMark, ...] = ()
    entries: tuple[PoolEntry, ...] = ()
    seen_so_far: Count
    immich_up_to: Count | None = None


class CheckComplete(Model):
    outcome: Literal["complete"] = "complete"


class CheckIncomplete(Model):
    outcome: Literal["incomplete"] = "incomplete"
    reason: Literal["over_1000_at_one_instant"]


class CheckFailed(Model):
    outcome: Literal["failed"] = "failed"
    problem: SourceProblem


CheckFinish = CheckComplete | CheckIncomplete | CheckFailed


class LibraryWorkerStore(Protocol):
    """The media worker's whole view of the store (slices C1 for contacts and lists, C2 for
    checks). Implemented by central.infra.photo_library_store.PgPhotoLibrary; media tests use
    tests/support/library_store_fake.py, held to the same behaviour by the conformance suite."""

    def begin_contact(self, connection_ref: ConnectionRef) -> ContactTicket | None:
        """Take the next contact number and the secret, and queue the connection's next check at
        `policy.next_check_due(now, now)` in the same transaction (so a contact that raises still
        leaves its next one queued); None, and nothing queued, for an unknown or keyless one."""
        ...

    def connection_secret(self, connection_ref: ConnectionRef) -> ConnectionSecret | None:
        """The key and URL for a fetch or a thumbnail (preparation, M3); None: unknown or keyless."""
        ...

    def record_contact(self, ticket: ContactTicket, result: ContactResult) -> bool:
        """Apply iff `ticket.contact_number` is newer than the last applied (False: stale, nothing
        written). Health through policy.contact_health; the first passing contact binds the
        Immich user; counts kept from a passing contact."""
        ...

    def record_list(self, connection_ref: ConnectionRef, kind: ListKind,
                    items: Sequence[LibraryAlbum | LibraryPerson | Place | LibraryTag] | None,
                    error: str | None) -> None:
        """A listing replaces that kind's stored list; a failure (error code) keeps it and its
        age. Exactly one of `items` and `error`. No count cap (owner 2026-10-09)."""
        ...

    def begin_check(self, pool_key: PoolKey) -> CheckLease | None:
        """Resume the pool's running check from its stored progress, or start the next check
        number; either way the latest step's start (`step_at`) becomes now. Starting a check
        deletes the pages an earlier check of this pool left (one that never finished). None
        when the pool is gone, unwanted, or its connection has no key; an unwanted or keyless
        pool that still stands has its next check queued at its due time
        (`policy.next_check_due(now, now)`), so its checks go on should it be wanted again."""
        ...

    def known_revisions(self, connection_ref: ConnectionRef,
                        upstream_ids: Sequence[LibraryRef]) -> dict[str, KnownRevision]:
        """The recorded revisions of these Immich assets, by upstream id: of an asset's
        revisions, the one last written (`changed_at`). Immich's `updated_at` is a compared
        fact (`record_step`), so the revision Immich last moved is the row last written."""
        ...

    def record_step(self, lease: CheckLease, step: CheckStep) -> bool:
        """In one transaction, fenced by `lease.check_number` (False: superseded, nothing
        written): store the marks, then record each entry, except an entry whose upstream id
        carries a mark of this check (stored now or by an earlier step): the subtraction's one
        home. Store the progress and queue the next step.

        A pass writes what changed, plus one page per step for what it saw (decision 0033):
        - The step's marks are stored as one page per mark kind, and the upstream ids of the
          entries it records as one `seen` page (`photo_check_pages`: one row holding the ids),
          never a row per id.
        - A row of `library_assets` or `photo_pool_rows` is written only when it is new or a
          stored fact differs. Compared: an asset's kind, taken time and, when the step read
          them (an InPool), the original's five facts and its revision's id, width, height,
          duration and `updated_at`; a pool row's outcome, reason and revision.
        - A written row's `changed_at` is now and its `changed_by` is `library-check`; a new
          row's `created_at` and `created_by` too, and they never change after.

        Never, for a row whose facts are as stored: a write, a row lock (a guarded
        `ON CONFLICT DO UPDATE ... WHERE` locks and logs the row it leaves alone), or a moved
        `changed_at`. So the stored facts are read without a lock and only the rows that differ
        are upserted, in Immich-id order (two pools' steps lock shared rows in one order).

        Errors: a database error propagates with nothing written; the step is retried, and once
        its retries run out `check_step_failed` queues the next check (which resumes from the
        stored progress)."""
        ...

    def unseen_rows(self, lease: CheckLease, limit: int) -> tuple[LibraryRef, ...]:
        """Up to `limit` of the pool's rows this check has neither seen nor marked, by Immich id
        (follow-up S4): the rows its Re-check phase must ask Immich about, one at a time. A row
        marked by this check (excluded, a stacked copy) is not among them: it counts as gone.
        Empty for a superseded lease.

        Seen or marked means: in a page of this check. The pages are read once a call as one
        set of ids joined to the pool's rows, never searched once per row (a page holds 1,000
        ids): 21,000 rows against 25 pages answer within a second."""
        ...

    def record_recheck(self, lease: CheckLease, ref: LibraryRef, matches: bool) -> bool:
        """One re-checked row, fenced as `record_step` (False: superseded, nothing written):
        `matches` keeps the row as seen by this check (a `seen` page of that one id; the row
        itself is not written); otherwise the row is removed, the only removal of a row the
        check did not see. Queues the next step."""
        ...

    def finish_check(self, lease: CheckLease, finish: CheckFinish) -> bool:
        """Complete: remove the rows this check marked (the subtraction) and record the time; a
        row it did not see stays, since only `record_recheck` removes one (follow-up S4).
        Incomplete or failed: remove nothing (design rule 2). Fenced as `record_step`.
        However it finishes, the check's pages are deleted: none outlives its check, and the
        pool's next check is queued in the same transaction: at once when a Check now came while
        this check ran (`check_requested`), else at `policy.next_check_due(now, now)`."""
        ...

    def check_step_failed(self, pool_key: PoolKey) -> None:
        """A step that raised until its retries ran out: queue the pool's next check at
        `policy.next_check_due(now, now)`, as a completion does, so a failure never stops a
        pool's checks. Nothing for a pool that is gone."""
        ...

    def frame_outputs(self) -> tuple[FrameOutput, ...]:
        """Every Frame's Frame output (`central.infra.display_store.frame_outputs_in`, its own
        transaction): what the rendition choice must cover (slice A1; read by A4)."""
        ...

    def copy_sizes(self, asset_id: str) -> dict[MeasurableCopy, CopySize]:
        """Every copy of this revision Photo Wall has measured (its photo row's `copies`).
        Empty for an id that is no photo's current revision."""
        ...

    def record_copies(self, asset_id: str, measured: Sequence[MeasuredCopy]) -> None:
        """After a fetch: keep each measured copy's type and size at the database's time, one
        entry per copy in the photo row's `copies`. Idempotent; a cache of Immich, never the
        source of truth (a fetch always measures what it downloads). An id that is no photo's
        current revision writes nothing."""
        ...

    def pool_thumbnail(self, asset_id: str) -> PoolThumbnail | None:
        """The library identity of a row of a wanted pool with this asset id, or None: only such
        an id may be referenced, fetched or served."""
        ...

    def retire_unwanted(self) -> frozenset[str]:
        """Maintenance: drafts older than DRAFT_KEEP_SECONDS go; pools nothing wants go with
        their rows and marks; library-thumbnail records no wanted pool row selects go. Returns
        the thumbnail ids still recorded, so the worker discards every other file."""
        ...


# --- Coordination side -------------------------------------------------------------------------


class LeanMember(PoolMember):
    """A Scene line member as the store ranks it (follow-up S3): a pool photo and the query's
    pool keys that hold it; hydrated apart (central/media_repository.py `hydrate_in`)."""

    pool_keys: tuple[PoolKey, ...]


class RankedLine(Model):
    """`ScenePoolReader.ranked_line_in`'s answer: the ranked top of a line, and the wrap mark's
    row (the query's `after`, when the line holds it)."""

    members: tuple[LeanMember, ...] = ()
    after: LeanMember | None = None


class ScenePoolReader(Protocol):
    """What the Planner reads of the photo library each pass (follow-up S3, design rule 3:
    only what the plan needs, fresh): never a whole pool."""

    def source_lines_in(self, conn: Any, source_refs: set[str]) -> dict[str, SourceLine]:
        """Each named saved Source revision's pool key, readiness and emptiness, in the caller's
        transaction; a ref naming none is left out."""
        ...

    def ranked_line_in(self, conn: Any, q: LineQuery) -> RankedLine:
        """The top `q.limit` of a Scene's line in SQL: tier, then pass order
        (central/wall_plan/order.py `ORDERS`), size and capture time read now."""
        ...

    def holding_in(self, conn: Any, pool_keys: Iterable[str], asset_ids: Iterable[str],
                   ) -> dict[str, list[str]]:
        """Which of `pool_keys` hold each of `asset_ids` in their pool, in the caller's
        transaction; an asset none of them holds is left out."""
        ...

    def fitting_in(self, conn: Any, pool_keys: Iterable[str], shape: ShapeBounds, *, limit: int) -> int:
        """How many in-pool photos of `pool_keys` `shape` admits, each once, up to `limit`."""
        ...
