"""ChangeTwin: check a proposed Cisco IOS change before it is deployed.

For each of six named rules (R1 to R6) ChangeTwin answers PASS, FAIL or UNKNOWN with a reason.
It uses Batfish for the analysis and a coverage gate that refuses to say PASS when an input the
rule depends on is missing or not understood. The engine modules (M1 to M4) arrive in Phase 2;
Phase 0 provides the package, its exceptions (``changetwin.errors``) and the golden-file checker
(``changetwin.golden``).
"""

__version__ = "0.0.0"

__all__ = ["__version__"]
