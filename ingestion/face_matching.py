import json
import math
from decimal import Decimal, ROUND_HALF_UP

from users.models import Person

from .serializers import face_vector


def best_face_match(incoming: list[float]) -> tuple[Person | None, float | None]:
    """Return the best person and cosine, or (None, None)."""
    incoming_norm = math.sqrt(math.fsum(value * value for value in incoming))
    best_person = None
    best_similarity = None
    for person in Person.objects.order_by("id").iterator():
        try:
            registered = face_vector(json.loads(person.face_embedding))
        except (ValueError, TypeError) as error:
            raise ValueError("invalid registered face vector") from error
        registered_norm = math.sqrt(math.fsum(value * value for value in registered))
        similarity = math.fsum(
            left * right for left, right in zip(incoming, registered)
        ) / (incoming_norm * registered_norm)
        similarity = max(-1.0, min(1.0, similarity))
        if best_similarity is None or similarity > best_similarity:
            best_person = person
            best_similarity = similarity
    return best_person, best_similarity


def rounded_similarity(similarity: float | Decimal) -> Decimal:
    return Decimal(str(similarity)).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)
