"""Configuration-versioned Pilot membership and report predicates."""

from __future__ import annotations

from uuid import UUID

from pydantic import Field

from scbench.core import ExclusionFlagReason, StrictModel


class PilotConfiguration(StrictModel):
    configuration_version: str = Field(min_length=1)
    participant_ids: frozenset[str] = Field(default_factory=frozenset)
    run_ids: frozenset[str] = Field(default_factory=frozenset)


class ParticipantPilotMembership(StrictModel):
    participant_id: str
    configuration_version: str
    is_pilot: bool


class RunPilotMembership(StrictModel):
    run_id: str
    configuration_version: str
    participant_id: str | None = None
    is_pilot: bool
    exclusion_reason: ExclusionFlagReason | None = None


class PilotService:
    def __init__(self, configurations: tuple[PilotConfiguration, ...] = ()) -> None:
        self._configurations: dict[str, PilotConfiguration] = {}
        for configuration in configurations:
            self.register_configuration(configuration)

    def register_configuration(self, configuration: PilotConfiguration) -> None:
        existing = self._configurations.get(configuration.configuration_version)
        if existing is not None and existing != configuration:
            raise ValueError("Pilot membership for a configuration version is immutable")
        self._configurations[configuration.configuration_version] = configuration

    def _configuration(self, version: str) -> PilotConfiguration:
        try:
            return self._configurations[version]
        except KeyError as error:
            raise KeyError(f"unknown Pilot configuration version {version!r}") from error

    def participant_membership(
        self, participant_id: str, configuration_version: str
    ) -> ParticipantPilotMembership:
        configuration = self._configuration(configuration_version)
        return ParticipantPilotMembership(
            participant_id=participant_id,
            configuration_version=configuration_version,
            is_pilot=participant_id in configuration.participant_ids,
        )

    def run_membership(
        self,
        run_id: UUID | str,
        configuration_version: str,
        *,
        participant_id: str | None = None,
    ) -> RunPilotMembership:
        configuration = self._configuration(configuration_version)
        identifier = str(run_id)
        is_pilot = identifier in configuration.run_ids or (
            participant_id is not None and participant_id in configuration.participant_ids
        )
        return RunPilotMembership(
            run_id=identifier,
            configuration_version=configuration_version,
            participant_id=participant_id,
            is_pilot=is_pilot,
            exclusion_reason=ExclusionFlagReason.PILOT if is_pilot else None,
        )

    @staticmethod
    def include_in_report(membership: RunPilotMembership, *, pilot_report: bool) -> bool:
        """One predicate shared by the Pilot gate and every report selector."""

        return membership.is_pilot if pilot_report else not membership.is_pilot

    def pilot_report_label(self) -> str:
        return "Pilot"
