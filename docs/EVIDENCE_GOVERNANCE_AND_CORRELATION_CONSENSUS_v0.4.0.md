# NEXORA Evidence Governance and Correlation-Aware Consensus v0.4.0

## Origin and adaptation
This capability is a NEXORA-native adaptation of the evidence governance, freshness, dependency and correlation-aware consensus concepts inspected in AURORA-CEO. It is not a blind copy of the source package.

## Behavior
- Every evidence item has a unique ID, source, capability, subject, direction, confidence, reliability, weight, event timestamp, observed timestamp, dependency keys and optional provider/model version and artifact reference.
- Freshness is policy-driven: FRESH is accepted at full weight; STALE is accepted with a deterministic discount; EXPIRED and FUTURE_DATED evidence are rejected and retained in the result.
- Evidence sharing one or more dependency keys is joined into a correlation cluster, including transitive dependencies.
- Each cluster is capped at its strongest member's effective weight so repeated summaries of the same upstream observation do not create multiple independent votes.
- Consensus reports directional score, agreement, conflict, confidence, independent cluster count, raw/adjusted weight, accepted evidence and rejected evidence.

## Safety boundary
This engine does not create investment recommendations, change portfolio weights, approve orders or override the independent Risk Gate. A consensus score is not a probability of profit or a calibrated forecast. Policies and reliability values require asset-class-specific validation.

## Known limitations
- The first version uses explicit dependency keys; it does not infer common lineage from model/provider identity or semantic similarity.
- The freshness policy is passed by the caller and must be configured by data capability (quotes, macro releases, filings, news, etc.).
- Persistence, signed provenance, external audit anchoring and model calibration are separate work items.
- Correlation clustering is deterministic and conservative but must be stress-tested against large dependency graphs before high-volume deployment.

## Tests
Dedicated tests cover freshness, stale discount, future/expired rejection, duplicate IDs, subject consistency, transitive dependency clustering, correlation discount and non-finite values. GitHub Actions is the validation authority; no local test execution is claimed.
