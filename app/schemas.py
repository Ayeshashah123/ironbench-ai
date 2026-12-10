from typing import List, Optional, Literal
from pydantic import BaseModel, Field


class RootCauseCandidate(BaseModel):
    rank: int = Field(..., description="1 for most likely, 2 for second most likely")
    component: str = Field(..., description="Exact failing part or subsystem, e.g., 'OVP Relay', 'Front Swivel Hub Seal', or 'Cylinder 2 Ignition Coil'")
    confidence_percent: int = Field(..., ge=1, le=100)
    reasoning: str = Field(..., description="Why the symptom, photo, or OBD code points to this root cause")


class VerificationTest(BaseModel):
    test_name: str = Field(..., description="Fastest 5-minute physical or OBD check before buying parts")
    tools_needed: List[str] = Field(..., description="Workshop tools needed, e.g., 'Multimeter', 'Screwdriver', 'OBD Live Data'")
    steps: List[str] = Field(..., description="Step-by-step verification instructions")
    pass_condition: str = Field(..., description="What result confirms this part is GOOD")
    fail_condition: str = Field(..., description="What result proves this part is BROKEN")


class RepairPlan(BaseModel):
    severity: Literal["Low - Monitor", "Moderate - Schedule Repair", "High - Do Not Drive / Structural"]
    restoration_classification: Literal[
        "Not Applicable",
        "Surface Rust - Sand & Seal",
        "Structural Rot - Cut & Weld",
        "Mechanical / Vacuum Overhaul"
    ] = "Not Applicable"
    steps: List[str] = Field(..., description="Step-by-step repair or restoration procedure")
    parts_and_consumables: List[str] = Field(..., description="Specific parts, gaskets, relays, or bodywork materials needed")
    workshop_safety_warning: str = Field(..., description="Critical safety warning, e.g., jack stands, battery disconnect, fuel pressure")


class DiagnosticResponse(BaseModel):
    engine_name: str = Field(default="IronBench AI", description="Always set to 'IronBench AI'")
    stage: Literal["TRIAGE", "VERIFY", "SOLVE"] = Field(
        ...,
        description="TRIAGE if critical info is missing; VERIFY if a 5-min test is needed first; SOLVE if confirmed or clear visual fault."
    )
    vehicle_category: Literal[
        "Passenger_Sedan_Hatchback",
        "Modern_SUV_Crossover",
        "4x4_Jeep_LadderFrame",
        "Vintage_Classic_Restoration"
    ]
    vehicle_era_mode: Literal["Modern_OBD2", "Transitional_EFI_Carb", "Classic_Mechanical_No_OBD"]
    triage_questions: List[str] = Field(
        default_factory=list,
        description="Max 3 targeted mechanic questions if stage is TRIAGE; empty if stage is VERIFY or SOLVE."
    )
    visual_findings: List[str] = Field(
        default_factory=list,
        description="Specific defects spotted in uploaded photos (rust grade, fluid leak color, vacuum hose crack, frayed wire)."
    )
    probable_root_causes: List[RootCauseCandidate] = Field(default_factory=list)
    verification_test: Optional[VerificationTest] = None
    repair_plan: Optional[RepairPlan] = None
    urdu_summary: str = Field(..., description="2-3 sentence plain Roman Urdu summary for workshop ustads/mechanics.")
