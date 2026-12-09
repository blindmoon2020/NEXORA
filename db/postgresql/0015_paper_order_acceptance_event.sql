-- NEXORA migration 0015: explicit accepted paper-order lifecycle event.
ALTER TABLE nexora.paper_order_lifecycle_events
    DROP CONSTRAINT IF EXISTS paper_order_lifecycle_events_event_type_check;
ALTER TABLE nexora.paper_order_lifecycle_events
    ADD CONSTRAINT paper_order_lifecycle_events_event_type_check
    CHECK (event_type IN ('accepted','cancelled','rejected'));
