"""Booking constraints — modality, language, interpreter, and visit-type compatibility."""

from __future__ import annotations

from src.medical.scheduling.models import BookingRequirements, SlotRecord, VisitModality


class BookingRuleViolation(ValueError):
    pass


def slot_matches_requirements(slot: SlotRecord, requirements: BookingRequirements) -> bool:
    if requirements.visit_type not in slot.visit_types:
        return False
    if requirements.modality not in slot.modalities:
        return False
    if requirements.language not in slot.languages:
        return False
    if requirements.interpreter_needed and not slot.interpreter_available:
        return False
    return True


def assert_slot_matches(slot: SlotRecord, requirements: BookingRequirements) -> None:
    if not slot_matches_requirements(slot, requirements):
        raise BookingRuleViolation("slot_does_not_satisfy_booking_rules")


def assert_modality_allowed(modality: VisitModality, *, virtual_enabled: bool = True) -> None:
    if modality == VisitModality.VIRTUAL and not virtual_enabled:
        raise BookingRuleViolation("virtual_modality_disabled")
