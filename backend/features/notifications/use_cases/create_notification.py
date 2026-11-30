"""Create-notification use case (T-033, RF-18; T-083, RF-18/RF-20).

Creates the in-app notifications for the eight RF-18 events and performs the
fanouts to every specialist: `IDEA_REQUESTED` (publication request) and
`IDEA_CALIBRATION_PENDING` (a published idea whose AI evaluation is ready to be
calibrated). Emission is bound in the composition root (`app/deps`), so this
feature is the only place that knows how to create a notification;
`ideas`/`assistant` never import it. The 6-field `ideaId` gives the recipient
direct access to the object (RF-12/RF-18).
"""

from features.notifications.infrastructure.notification_store import NotificationStore
from shared.contracts.roles import list_specialists


def message_for(event_type: str, reference: str) -> str:
    """The Spanish base message (RNF-4) for each of the eight RF-18 events.

    `reference` is the human-readable label of the idea (its title, falling
    back to the id when no title is available): raw ids are machine handles,
    not something a recipient should read (the payload's `ideaId` field keeps
    the id for navigation, RF-12/RF-18). The final-decision events may carry
    an extra detail (the decision note or reason): callers pass the full text
    through `create_notification`'s `message` override (the calibration-stage
    rejection reuses `IDEA_REJECTED` with a stage-specific text, RF-27).
    """
    if event_type == "IDEA_REFINED":
        return f"La IA refinó tu idea «{reference}»."
    if event_type == "IDEA_PUBLISHED":
        return f"Tu idea «{reference}» fue publicada."
    if event_type == "IDEA_REJECTED":
        return f"Tu idea «{reference}» fue rechazada."
    if event_type == "IDEA_REQUESTED":
        return f"El proponente solicitó publicar la idea «{reference}»."
    if event_type == "IDEA_ACCEPTED":
        return f"Tu idea «{reference}» fue aceptada."
    if event_type == "IDEA_ARCHIVED":
        return f"Tu idea «{reference}» fue archivada."
    if event_type == "IDEA_REEVALUATED":
        return f"Tu idea «{reference}» vuelve a la cola de calibración."
    if event_type == "IDEA_CALIBRATION_PENDING":
        return f"La evaluación de la IA de tu idea «{reference}» está lista para calibración."
    raise ValueError(f"Evento de notificación desconocido: {event_type!r}")


def create_notification(
    store: NotificationStore, *, user_id: str, event_type: str, idea_id: str,
    message: str | None = None,
) -> dict:
    """Creates and returns a single (unread) notification for `user_id`.

    `event_type` must be one of the RF-18 events; anything else raises
    (spec: "estos eventos y solo estos"). When `message` is omitted the
    canonical Spanish wording for the event is used.
    """
    return store.add(
        user_id=user_id,
        event_type=event_type,
        idea_id=idea_id,
        message=message if message is not None else message_for(event_type, idea_id),
    )


def fanout_requested(
    store: NotificationStore, directory, *, idea_id: str, message: str | None = None,
) -> list[dict]:
    """Fans `IDEA_REQUESTED` out to every active specialist (RF-18).

    Returns the list of created notifications (one per specialist, empty when
    no specialist exists). Active accounts only: a deactivated specialist never
    receives a notification but keeps their history.
    """
    created: list[dict] = []
    for specialist_id in list_specialists(directory):
        created.append(
            create_notification(store, user_id=specialist_id, event_type="IDEA_REQUESTED",
                                idea_id=idea_id, message=message)
        )
    return created


def fanout_calibration(
    store: NotificationStore, directory, *, idea_id: str, message: str | None = None,
) -> list[dict]:
    """Fans `IDEA_CALIBRATION_PENDING` out to every active specialist (T-083, RF-18).

    A published idea's AI evaluation is ready: every specialist is invited to
    calibrate it (RF-20). Same fanout contract as `fanout_requested` — one
    notification per active specialist, empty when none exists — but the caller
    guarantees it fires at most once per idea (the generation hook is
    idempotent, RNF-9).
    """
    created: list[dict] = []
    for specialist_id in list_specialists(directory):
        created.append(
            create_notification(store, user_id=specialist_id,
                                event_type="IDEA_CALIBRATION_PENDING",
                                idea_id=idea_id, message=message)
        )
    return created
