"""Simulated hospital EHR launch into MEDX workbench — SMART subset, synthetic only."""

from src.medical.workflow.hospital_launch.service import HospitalLaunchService, get_hospital_launch_service

__all__ = ["HospitalLaunchService", "get_hospital_launch_service"]