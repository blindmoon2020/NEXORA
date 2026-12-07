-- NEXORA migration 0008: atomic PostgreSQL paper fill accounting.
-- Requires pgcrypto for SHA-256 event-chain digests.
CREATE EXTENSION IF NOT EXISTS pgcrypto;

CREATE TABLE IF NOT EXISTS nexora.paper_accounting_accounts (
    tenant_id uuid NOT NULL,
    portfolio_id uuid NOT NULL,
    base_currency char(3) NOT NULL,
    cash_base numeric(28,10) NOT NULL CHECK (cash_base::text NOT IN ('NaN','Infinity','-Infinity')),
    realized_pnl_base numeric(28,10) NOT NULL DEFAULT 0
        CHECK (realized_pnl_base::text NOT IN ('NaN','Infinity','-Infinity')),
    fees_paid_base numeric(28,10) NOT NULL DEFAULT 0
        CHECK (fees_paid_base >= 0 AND fees_paid_base::text NOT IN ('NaN','Infinity','-Infinity')),
    last_executed_at timestamptz,
    audit_head_hash text NOT NULL DEFAULT repeat('0',64)
        CHECK (audit_head_hash ~ '^[0-9a-f]{64}$'),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (tenant_id, portfolio_id),
    FOREIGN KEY (tenant_id, portfolio_id)
        REFERENCES nexora.portfolios(tenant_id, portfolio_id),
    CHECK (base_currency = upper(trim(base_currency)))
);

CREATE OR REPLACE FUNCTION nexora.guard_paper_account_currency()
RETURNS trigger LANGUAGE plpgsql AS $guard$
DECLARE
    v_currency char(3);
BEGIN
    SELECT base_currency INTO v_currency
      FROM nexora.portfolios
     WHERE tenant_id=NEW.tenant_id AND portfolio_id=NEW.portfolio_id;
    IF NOT FOUND OR NEW.base_currency <> v_currency THEN
        RAISE EXCEPTION 'paper accounting base currency must match portfolio base currency';
    END IF;
    RETURN NEW;
END;
$guard$;
DROP TRIGGER IF EXISTS paper_account_currency_guard ON nexora.paper_accounting_accounts;
CREATE TRIGGER paper_account_currency_guard
    BEFORE INSERT OR UPDATE OF tenant_id,portfolio_id,base_currency
    ON nexora.paper_accounting_accounts
    FOR EACH ROW EXECUTE FUNCTION nexora.guard_paper_account_currency();

CREATE TABLE IF NOT EXISTS nexora.paper_accounting_positions (
    tenant_id uuid NOT NULL,
    portfolio_id uuid NOT NULL,
    instrument_id uuid NOT NULL REFERENCES nexora.instruments(instrument_id),
    quantity numeric(32,12) NOT NULL
        CHECK (quantity <> 0 AND quantity::text NOT IN ('NaN','Infinity','-Infinity')),
    average_cost_base numeric(28,10) NOT NULL
        CHECK (average_cost_base > 0 AND average_cost_base::text NOT IN ('NaN','Infinity','-Infinity')),
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (tenant_id, portfolio_id, instrument_id),
    FOREIGN KEY (tenant_id, portfolio_id)
        REFERENCES nexora.paper_accounting_accounts(tenant_id, portfolio_id)
);

CREATE TABLE IF NOT EXISTS nexora.paper_accounting_fills (
    tenant_id uuid NOT NULL,
    fill_id uuid NOT NULL,
    portfolio_id uuid NOT NULL,
    order_id uuid NOT NULL,
    base_currency char(3) NOT NULL,
    contract_multiplier numeric(20,8) NOT NULL CHECK (contract_multiplier > 0),
    price_fx_to_base numeric(20,10) NOT NULL CHECK (price_fx_to_base > 0),
    fee_fx_to_base numeric(20,10) NOT NULL CHECK (fee_fx_to_base > 0),
    fee_base numeric(28,10) NOT NULL CHECK (fee_base >= 0),
    cash_delta_base numeric(28,10) NOT NULL,
    realized_pnl_delta_base numeric(28,10) NOT NULL,
    position_quantity_after numeric(32,12) NOT NULL,
    average_cost_after_base numeric(28,10) NOT NULL,
    payload jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (tenant_id, fill_id),
    FOREIGN KEY (tenant_id, fill_id)
        REFERENCES nexora.paper_fills(tenant_id, fill_id),
    FOREIGN KEY (tenant_id, portfolio_id)
        REFERENCES nexora.paper_accounting_accounts(tenant_id, portfolio_id),
    CHECK (base_currency = upper(trim(base_currency)))
);

CREATE TABLE IF NOT EXISTS nexora.paper_accounting_audit (
    tenant_id uuid NOT NULL,
    audit_sequence bigint GENERATED ALWAYS AS IDENTITY,
    portfolio_id uuid NOT NULL,
    fill_id uuid NOT NULL,
    previous_hash text NOT NULL CHECK (previous_hash ~ '^[0-9a-f]{64}$'),
    event_hash text NOT NULL CHECK (event_hash ~ '^[0-9a-f]{64}$'),
    payload jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (tenant_id, audit_sequence),
    UNIQUE (tenant_id, fill_id),
    FOREIGN KEY (tenant_id, portfolio_id)
        REFERENCES nexora.paper_accounting_accounts(tenant_id, portfolio_id),
    FOREIGN KEY (tenant_id, fill_id)
        REFERENCES nexora.paper_accounting_fills(tenant_id, fill_id)
);
CREATE INDEX IF NOT EXISTS ix_paper_accounting_audit_portfolio_sequence
    ON nexora.paper_accounting_audit(tenant_id, portfolio_id, audit_sequence);

DROP TRIGGER IF EXISTS paper_accounting_fills_immutable ON nexora.paper_accounting_fills;
CREATE TRIGGER paper_accounting_fills_immutable
    BEFORE UPDATE OR DELETE ON nexora.paper_accounting_fills
    FOR EACH ROW EXECUTE FUNCTION nexora.reject_immutable_event_mutation();
DROP TRIGGER IF EXISTS paper_accounting_audit_immutable ON nexora.paper_accounting_audit;
CREATE TRIGGER paper_accounting_audit_immutable
    BEFORE UPDATE OR DELETE ON nexora.paper_accounting_audit
    FOR EACH ROW EXECUTE FUNCTION nexora.reject_immutable_event_mutation();

DO $$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY[
    'paper_accounting_accounts', 'paper_accounting_positions',
    'paper_accounting_fills', 'paper_accounting_audit'
  ] LOOP
    EXECUTE format('ALTER TABLE nexora.%I ENABLE ROW LEVEL SECURITY', t);
    EXECUTE format('ALTER TABLE nexora.%I FORCE ROW LEVEL SECURITY', t);
    EXECUTE format('DROP POLICY IF EXISTS tenant_isolation ON nexora.%I', t);
    EXECUTE format(
      'CREATE POLICY tenant_isolation ON nexora.%I USING (tenant_id = NULLIF(current_setting(''nexora.tenant_id'', true), '''')::uuid) WITH CHECK (tenant_id = NULLIF(current_setting(''nexora.tenant_id'', true), '''')::uuid)',
      t
    );
  END LOOP;
END $$;

CREATE OR REPLACE FUNCTION nexora.verify_paper_accounting_audit(p_portfolio_id uuid)
RETURNS boolean
LANGUAGE plpgsql
AS $$
DECLARE
    v_tenant uuid := NULLIF(current_setting('nexora.tenant_id', true), '')::uuid;
    v_head text;
    v_previous text := repeat('0',64);
    v_event record;
    v_expected text;
    v_audit_count bigint;
    v_fill_count bigint;
    v_unaccounted bigint;
BEGIN
    IF v_tenant IS NULL THEN
        RAISE EXCEPTION 'tenant context is required';
    END IF;
    SELECT audit_head_hash INTO v_head
      FROM nexora.paper_accounting_accounts
     WHERE tenant_id=v_tenant AND portfolio_id=p_portfolio_id;
    IF NOT FOUND THEN
        RETURN false;
    END IF;
    FOR v_event IN
        SELECT audit_sequence, fill_id, previous_hash, event_hash, payload
          FROM nexora.paper_accounting_audit
         WHERE tenant_id=v_tenant AND portfolio_id=p_portfolio_id
         ORDER BY audit_sequence
    LOOP
        IF v_event.previous_hash <> v_previous THEN
            RETURN false;
        END IF;
        v_expected := encode(digest(convert_to(
            v_previous || ':' || v_event.fill_id::text || ':' || v_event.payload::text,
            'UTF8'), 'sha256'), 'hex');
        IF v_expected <> v_event.event_hash THEN
            RETURN false;
        END IF;
        IF NOT EXISTS (
            SELECT 1 FROM nexora.paper_accounting_fills af
             WHERE af.tenant_id=v_tenant AND af.fill_id=v_event.fill_id
               AND af.portfolio_id=p_portfolio_id AND af.payload=v_event.payload
        ) THEN
            RETURN false;
        END IF;
        v_previous := v_event.event_hash;
    END LOOP;
    SELECT count(*) INTO v_audit_count
      FROM nexora.paper_accounting_audit
     WHERE tenant_id=v_tenant AND portfolio_id=p_portfolio_id;
    SELECT count(*) INTO v_fill_count
      FROM nexora.paper_accounting_fills
     WHERE tenant_id=v_tenant AND portfolio_id=p_portfolio_id;
    SELECT count(*) INTO v_unaccounted
      FROM nexora.paper_fills f
      JOIN nexora.paper_orders o
        ON o.tenant_id=f.tenant_id AND o.order_id=f.order_id
     WHERE f.tenant_id=v_tenant AND o.portfolio_id=p_portfolio_id
       AND NOT EXISTS (
           SELECT 1 FROM nexora.paper_accounting_fills af
            WHERE af.tenant_id=f.tenant_id AND af.fill_id=f.fill_id
       );
    RETURN v_head = v_previous
       AND v_audit_count = v_fill_count
       AND v_unaccounted = 0;
END;
$$;

CREATE OR REPLACE FUNCTION nexora.record_paper_fill_and_accounting(
    p_fill_id uuid,
    p_order_id uuid,
    p_execution_price numeric,
    p_executed_quantity numeric,
    p_fee_amount numeric,
    p_fee_currency char(3),
    p_executed_at timestamptz,
    p_contract_multiplier numeric,
    p_price_fx_to_base numeric,
    p_fee_fx_to_base numeric
) RETURNS uuid
LANGUAGE plpgsql
AS $$
DECLARE
    v_tenant uuid := NULLIF(current_setting('nexora.tenant_id', true), '')::uuid;
    v_order nexora.paper_orders%ROWTYPE;
    v_account nexora.paper_accounting_accounts%ROWTYPE;
    v_position nexora.paper_accounting_positions%ROWTYPE;
    v_existing nexora.paper_fills%ROWTYPE;
    v_accounting nexora.paper_accounting_fills%ROWTYPE;
    v_old_qty numeric(32,12) := 0;
    v_old_cost numeric(28,10) := 0;
    v_signed_qty numeric(32,12);
    v_new_qty numeric(32,12);
    v_unit_cost numeric(28,10);
    v_fee_base numeric(28,10);
    v_cash_delta numeric(28,10);
    v_realized numeric(28,10) := 0;
    v_average_cost numeric(28,10);
    v_closed numeric(32,12);
    v_filled numeric(32,12);
    v_new_status text;
    v_payload jsonb;
    v_previous_hash text;
    v_event_hash text;
BEGIN
    IF v_tenant IS NULL THEN
        RAISE EXCEPTION 'tenant context is required';
    END IF;
    IF p_fill_id IS NULL OR p_order_id IS NULL OR p_executed_at IS NULL
       OR NOT isfinite(p_executed_at)
       OR p_execution_price IS NULL OR p_executed_quantity IS NULL
       OR p_fee_amount IS NULL OR p_contract_multiplier IS NULL
       OR p_price_fx_to_base IS NULL OR p_fee_fx_to_base IS NULL
       OR p_execution_price::text IN ('NaN','Infinity','-Infinity')
       OR p_executed_quantity::text IN ('NaN','Infinity','-Infinity')
       OR p_fee_amount::text IN ('NaN','Infinity','-Infinity')
       OR p_contract_multiplier::text IN ('NaN','Infinity','-Infinity')
       OR p_price_fx_to_base::text IN ('NaN','Infinity','-Infinity')
       OR p_fee_fx_to_base::text IN ('NaN','Infinity','-Infinity')
       OR p_execution_price <= 0 OR p_executed_quantity <= 0
       OR p_fee_amount < 0 OR p_contract_multiplier <= 0
       OR p_price_fx_to_base <= 0 OR p_fee_fx_to_base <= 0
       OR p_execution_price <> round(p_execution_price,10)
       OR p_executed_quantity <> round(p_executed_quantity,12)
       OR p_fee_amount <> round(p_fee_amount,10)
       OR p_contract_multiplier <> round(p_contract_multiplier,8)
       OR p_price_fx_to_base <> round(p_price_fx_to_base,10)
       OR p_fee_fx_to_base <> round(p_fee_fx_to_base,10)
       OR abs(p_execution_price) >= 1000000000000000000
       OR abs(p_executed_quantity) >= 100000000000000000000
       OR abs(p_fee_amount) >= 1000000000000000000
       OR abs(p_contract_multiplier) >= 1000000000000
       OR abs(p_price_fx_to_base) >= 10000000000
       OR abs(p_fee_fx_to_base) >= 10000000000
       OR upper(trim(p_fee_currency)) !~ '^[A-Z]{3}$' THEN
        RAISE EXCEPTION 'invalid paper fill accounting parameters';
    END IF;

    SELECT * INTO v_order
      FROM nexora.paper_orders
     WHERE tenant_id=v_tenant AND order_id=p_order_id
     FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'paper order not found';
    END IF;


    SELECT * INTO v_account
      FROM nexora.paper_accounting_accounts
     WHERE tenant_id=v_tenant AND portfolio_id=v_order.portfolio_id
     FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'paper accounting account is not initialized';
    END IF;
    IF NOT nexora.verify_paper_accounting_audit(v_order.portfolio_id) THEN
        RAISE EXCEPTION 'paper accounting audit chain is invalid';
    END IF;

    SELECT * INTO v_existing
      FROM nexora.paper_fills
     WHERE tenant_id=v_tenant AND fill_id=p_fill_id;
    IF FOUND THEN
        SELECT * INTO v_accounting
          FROM nexora.paper_accounting_fills
         WHERE tenant_id=v_tenant AND fill_id=p_fill_id;
        IF NOT FOUND
           OR v_existing.order_id <> p_order_id
           OR v_existing.execution_price <> p_execution_price
           OR v_existing.executed_quantity <> p_executed_quantity
           OR v_existing.fee_amount <> p_fee_amount
           OR v_existing.fee_currency <> p_fee_currency
           OR v_existing.executed_at <> p_executed_at
           OR v_accounting.contract_multiplier <> p_contract_multiplier
           OR v_accounting.price_fx_to_base <> p_price_fx_to_base
           OR v_accounting.fee_fx_to_base <> p_fee_fx_to_base THEN
            RAISE EXCEPTION 'conflicting or incomplete duplicate paper fill';
        END IF;
        IF NOT nexora.verify_paper_accounting_audit(v_order.portfolio_id) THEN
            RAISE EXCEPTION 'paper accounting audit chain is invalid';
        END IF;
        RETURN p_fill_id;
    END IF;

    IF v_account.last_executed_at IS NOT NULL
       AND p_executed_at < v_account.last_executed_at THEN
        RAISE EXCEPTION 'paper fill timestamps must be monotonic';
    END IF;
    IF v_order.order_status NOT IN ('pending','accepted','partially_filled') THEN
        RAISE EXCEPTION 'terminal paper order cannot accept fills';
    END IF;
    SELECT COALESCE(sum(executed_quantity),0) INTO v_filled
      FROM nexora.paper_fills
     WHERE tenant_id=v_tenant AND order_id=p_order_id;
    IF v_filled + p_executed_quantity > v_order.quantity THEN
        RAISE EXCEPTION 'paper fill would overfill order';
    END IF;

    SELECT * INTO v_position
      FROM nexora.paper_accounting_positions
     WHERE tenant_id=v_tenant AND portfolio_id=v_order.portfolio_id
       AND instrument_id=v_order.instrument_id
     FOR UPDATE;
    IF FOUND THEN
        v_old_qty := v_position.quantity;
        v_old_cost := v_position.average_cost_base;
    END IF;

    v_signed_qty := CASE WHEN v_order.side='buy'
                         THEN p_executed_quantity ELSE -p_executed_quantity END;
    v_unit_cost := p_execution_price * p_contract_multiplier * p_price_fx_to_base;
    v_fee_base := p_fee_amount * p_fee_fx_to_base;
    v_cash_delta := -v_signed_qty * v_unit_cost - v_fee_base;
    v_new_qty := v_old_qty + v_signed_qty;

    IF abs(v_old_qty) <= 0.000000000001 THEN
        v_average_cost := v_unit_cost;
    ELSIF v_old_qty * v_signed_qty > 0 THEN
        v_average_cost := (
            abs(v_old_qty) * v_old_cost + abs(v_signed_qty) * v_unit_cost
        ) / (abs(v_old_qty) + abs(v_signed_qty));
    ELSE
        v_closed := least(abs(v_old_qty), abs(v_signed_qty));
        v_realized := v_closed * (v_unit_cost - v_old_cost)
                      * CASE WHEN v_old_qty > 0 THEN 1 ELSE -1 END;
        IF abs(v_new_qty) <= 0.000000000001 THEN
            v_new_qty := 0;
            v_average_cost := 0;
        ELSIF v_old_qty * v_new_qty < 0 THEN
            v_average_cost := v_unit_cost;
        ELSE
            v_average_cost := v_old_cost;
        END IF;
    END IF;

    INSERT INTO nexora.paper_fills(
        tenant_id,fill_id,order_id,execution_price,executed_quantity,
        fee_amount,fee_currency,executed_at
    ) VALUES (
        v_tenant,p_fill_id,p_order_id,p_execution_price,p_executed_quantity,
        p_fee_amount,upper(trim(p_fee_currency)),p_executed_at
    );

    v_payload := jsonb_build_object(
        'fill_id',p_fill_id,'order_id',p_order_id,'portfolio_id',v_order.portfolio_id,
        'instrument_id',v_order.instrument_id,'side',v_order.side,
        'execution_price',p_execution_price,'executed_quantity',p_executed_quantity,
        'fee_amount',p_fee_amount,'fee_currency',upper(trim(p_fee_currency)),
        'executed_at',p_executed_at,'base_currency',v_account.base_currency,
        'contract_multiplier',p_contract_multiplier,'price_fx_to_base',p_price_fx_to_base,
        'fee_fx_to_base',p_fee_fx_to_base,'fee_base',v_fee_base,
        'cash_delta_base',v_cash_delta,'realized_pnl_delta_base',v_realized,
        'position_quantity_after',v_new_qty,'average_cost_after_base',v_average_cost
    );
    v_previous_hash := v_account.audit_head_hash;
    v_event_hash := encode(digest(convert_to(
        v_previous_hash || ':' || p_fill_id::text || ':' || v_payload::text,
        'UTF8'), 'sha256'), 'hex');

    INSERT INTO nexora.paper_accounting_fills(
        tenant_id,fill_id,portfolio_id,order_id,base_currency,
        contract_multiplier,price_fx_to_base,fee_fx_to_base,fee_base,
        cash_delta_base,realized_pnl_delta_base,position_quantity_after,
        average_cost_after_base,payload
    ) VALUES (
        v_tenant,p_fill_id,v_order.portfolio_id,p_order_id,v_account.base_currency,
        p_contract_multiplier,p_price_fx_to_base,p_fee_fx_to_base,v_fee_base,
        v_cash_delta,v_realized,v_new_qty,v_average_cost,v_payload
    );
    INSERT INTO nexora.paper_accounting_audit(
        tenant_id,portfolio_id,fill_id,previous_hash,event_hash,payload
    ) VALUES (
        v_tenant,v_order.portfolio_id,p_fill_id,v_previous_hash,v_event_hash,v_payload
    );

    IF abs(v_new_qty) <= 0.000000000001 THEN
        DELETE FROM nexora.paper_accounting_positions
         WHERE tenant_id=v_tenant AND portfolio_id=v_order.portfolio_id
           AND instrument_id=v_order.instrument_id;
    ELSE
        INSERT INTO nexora.paper_accounting_positions(
            tenant_id,portfolio_id,instrument_id,quantity,average_cost_base,updated_at
        ) VALUES (
            v_tenant,v_order.portfolio_id,v_order.instrument_id,v_new_qty,v_average_cost,clock_timestamp()
        )
        ON CONFLICT (tenant_id,portfolio_id,instrument_id) DO UPDATE
           SET quantity=EXCLUDED.quantity,
               average_cost_base=EXCLUDED.average_cost_base,
               updated_at=clock_timestamp();
    END IF;

    UPDATE nexora.paper_accounting_accounts
       SET cash_base=cash_base+v_cash_delta,
           realized_pnl_base=realized_pnl_base+v_realized,
           fees_paid_base=fees_paid_base+v_fee_base,
           last_executed_at=p_executed_at,
           audit_head_hash=v_event_hash,
           updated_at=clock_timestamp()
     WHERE tenant_id=v_tenant AND portfolio_id=v_order.portfolio_id;

    v_new_status := CASE WHEN v_filled+p_executed_quantity >= v_order.quantity
                         THEN 'filled' ELSE 'partially_filled' END;
    UPDATE nexora.paper_orders
       SET order_status=v_new_status, updated_at=clock_timestamp()
     WHERE tenant_id=v_tenant AND order_id=p_order_id;
    RETURN p_fill_id;
END;
$$;

-- Functions execute with caller privileges and preserve forced tenant RLS.
 THEN
        RAISE EXCEPTION 'invalid paper fill accounting parameters';
    END IF;

    SELECT * INTO v_order
      FROM nexora.paper_orders
     WHERE tenant_id=v_tenant AND order_id=p_order_id
     FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'paper order not found';
    END IF;

    SELECT * INTO v_existing
      FROM nexora.paper_fills
     WHERE tenant_id=v_tenant AND fill_id=p_fill_id;
    IF FOUND THEN
        SELECT * INTO v_accounting
          FROM nexora.paper_accounting_fills
         WHERE tenant_id=v_tenant AND fill_id=p_fill_id;
        IF NOT FOUND
           OR v_existing.order_id <> p_order_id
           OR v_existing.execution_price <> p_execution_price
           OR v_existing.executed_quantity <> p_executed_quantity
           OR v_existing.fee_amount <> p_fee_amount
           OR v_existing.fee_currency <> p_fee_currency
           OR v_existing.executed_at <> p_executed_at
           OR v_accounting.contract_multiplier <> p_contract_multiplier
           OR v_accounting.price_fx_to_base <> p_price_fx_to_base
           OR v_accounting.fee_fx_to_base <> p_fee_fx_to_base THEN
            RAISE EXCEPTION 'conflicting or incomplete duplicate paper fill';
        END IF;
        IF NOT nexora.verify_paper_accounting_audit(v_order.portfolio_id) THEN
            RAISE EXCEPTION 'paper accounting audit chain is invalid';
        END IF;
        RETURN p_fill_id;
    END IF;

    SELECT * INTO v_account
      FROM nexora.paper_accounting_accounts
     WHERE tenant_id=v_tenant AND portfolio_id=v_order.portfolio_id
     FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'paper accounting account is not initialized';
    END IF;
    IF NOT nexora.verify_paper_accounting_audit(v_order.portfolio_id) THEN
        RAISE EXCEPTION 'paper accounting audit chain is invalid';
    END IF;
    IF v_account.last_executed_at IS NOT NULL
       AND p_executed_at < v_account.last_executed_at THEN
        RAISE EXCEPTION 'paper fill timestamps must be monotonic';
    END IF;
    IF v_order.order_status NOT IN ('pending','accepted','partially_filled') THEN
        RAISE EXCEPTION 'terminal paper order cannot accept fills';
    END IF;
    SELECT COALESCE(sum(executed_quantity),0) INTO v_filled
      FROM nexora.paper_fills
     WHERE tenant_id=v_tenant AND order_id=p_order_id;
    IF v_filled + p_executed_quantity > v_order.quantity THEN
        RAISE EXCEPTION 'paper fill would overfill order';
    END IF;

    SELECT * INTO v_position
      FROM nexora.paper_accounting_positions
     WHERE tenant_id=v_tenant AND portfolio_id=v_order.portfolio_id
       AND instrument_id=v_order.instrument_id
     FOR UPDATE;
    IF FOUND THEN
        v_old_qty := v_position.quantity;
        v_old_cost := v_position.average_cost_base;
    END IF;

    v_signed_qty := CASE WHEN v_order.side='buy'
                         THEN p_executed_quantity ELSE -p_executed_quantity END;
    v_unit_cost := p_execution_price * p_contract_multiplier * p_price_fx_to_base;
    v_fee_base := p_fee_amount * p_fee_fx_to_base;
    v_cash_delta := -v_signed_qty * v_unit_cost - v_fee_base;
    v_new_qty := v_old_qty + v_signed_qty;

    IF abs(v_old_qty) <= 0.000000000001 THEN
        v_average_cost := v_unit_cost;
    ELSIF v_old_qty * v_signed_qty > 0 THEN
        v_average_cost := (
            abs(v_old_qty) * v_old_cost + abs(v_signed_qty) * v_unit_cost
        ) / (abs(v_old_qty) + abs(v_signed_qty));
    ELSE
        v_closed := least(abs(v_old_qty), abs(v_signed_qty));
        v_realized := v_closed * (v_unit_cost - v_old_cost)
                      * CASE WHEN v_old_qty > 0 THEN 1 ELSE -1 END;
        IF abs(v_new_qty) <= 0.000000000001 THEN
            v_new_qty := 0;
            v_average_cost := 0;
        ELSIF v_old_qty * v_new_qty < 0 THEN
            v_average_cost := v_unit_cost;
        ELSE
            v_average_cost := v_old_cost;
        END IF;
    END IF;

    INSERT INTO nexora.paper_fills(
        tenant_id,fill_id,order_id,execution_price,executed_quantity,
        fee_amount,fee_currency,executed_at
    ) VALUES (
        v_tenant,p_fill_id,p_order_id,p_execution_price,p_executed_quantity,
        p_fee_amount,upper(trim(p_fee_currency)),p_executed_at
    );

    v_payload := jsonb_build_object(
        'fill_id',p_fill_id,'order_id',p_order_id,'portfolio_id',v_order.portfolio_id,
        'instrument_id',v_order.instrument_id,'side',v_order.side,
        'execution_price',p_execution_price,'executed_quantity',p_executed_quantity,
        'fee_amount',p_fee_amount,'fee_currency',upper(trim(p_fee_currency)),
        'executed_at',p_executed_at,'base_currency',v_account.base_currency,
        'contract_multiplier',p_contract_multiplier,'price_fx_to_base',p_price_fx_to_base,
        'fee_fx_to_base',p_fee_fx_to_base,'fee_base',v_fee_base,
        'cash_delta_base',v_cash_delta,'realized_pnl_delta_base',v_realized,
        'position_quantity_after',v_new_qty,'average_cost_after_base',v_average_cost
    );
    v_previous_hash := v_account.audit_head_hash;
    v_event_hash := encode(digest(convert_to(
        v_previous_hash || ':' || p_fill_id::text || ':' || v_payload::text,
        'UTF8'), 'sha256'), 'hex');

    INSERT INTO nexora.paper_accounting_fills(
        tenant_id,fill_id,portfolio_id,order_id,base_currency,
        contract_multiplier,price_fx_to_base,fee_fx_to_base,fee_base,
        cash_delta_base,realized_pnl_delta_base,position_quantity_after,
        average_cost_after_base,payload
    ) VALUES (
        v_tenant,p_fill_id,v_order.portfolio_id,p_order_id,v_account.base_currency,
        p_contract_multiplier,p_price_fx_to_base,p_fee_fx_to_base,v_fee_base,
        v_cash_delta,v_realized,v_new_qty,v_average_cost,v_payload
    );
    INSERT INTO nexora.paper_accounting_audit(
        tenant_id,portfolio_id,fill_id,previous_hash,event_hash,payload
    ) VALUES (
        v_tenant,v_order.portfolio_id,p_fill_id,v_previous_hash,v_event_hash,v_payload
    );

    IF abs(v_new_qty) <= 0.000000000001 THEN
        DELETE FROM nexora.paper_accounting_positions
         WHERE tenant_id=v_tenant AND portfolio_id=v_order.portfolio_id
           AND instrument_id=v_order.instrument_id;
    ELSE
        INSERT INTO nexora.paper_accounting_positions(
            tenant_id,portfolio_id,instrument_id,quantity,average_cost_base,updated_at
        ) VALUES (
            v_tenant,v_order.portfolio_id,v_order.instrument_id,v_new_qty,v_average_cost,clock_timestamp()
        )
        ON CONFLICT (tenant_id,portfolio_id,instrument_id) DO UPDATE
           SET quantity=EXCLUDED.quantity,
               average_cost_base=EXCLUDED.average_cost_base,
               updated_at=clock_timestamp();
    END IF;

    UPDATE nexora.paper_accounting_accounts
       SET cash_base=cash_base+v_cash_delta,
           realized_pnl_base=realized_pnl_base+v_realized,
           fees_paid_base=fees_paid_base+v_fee_base,
           last_executed_at=p_executed_at,
           audit_head_hash=v_event_hash,
           updated_at=clock_timestamp()
     WHERE tenant_id=v_tenant AND portfolio_id=v_order.portfolio_id;

    v_new_status := CASE WHEN v_filled+p_executed_quantity >= v_order.quantity
                         THEN 'filled' ELSE 'partially_filled' END;
    UPDATE nexora.paper_orders
       SET order_status=v_new_status, updated_at=clock_timestamp()
     WHERE tenant_id=v_tenant AND order_id=p_order_id;
    RETURN p_fill_id;
END;
$$;

-- Functions execute with caller privileges and preserve forced tenant RLS.
 THEN
        RAISE EXCEPTION 'invalid paper fill accounting parameters';
    END IF;

    SELECT * INTO v_order
      FROM nexora.paper_orders
     WHERE tenant_id=v_tenant AND order_id=p_order_id
     FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'paper order not found';
    END IF;


    SELECT * INTO v_existing
      FROM nexora.paper_fills
     WHERE tenant_id=v_tenant AND fill_id=p_fill_id;
    IF FOUND THEN
        SELECT * INTO v_accounting
          FROM nexora.paper_accounting_fills
         WHERE tenant_id=v_tenant AND fill_id=p_fill_id;
        IF NOT FOUND
           OR v_existing.order_id <> p_order_id
           OR v_existing.execution_price <> p_execution_price
           OR v_existing.executed_quantity <> p_executed_quantity
           OR v_existing.fee_amount <> p_fee_amount
           OR v_existing.fee_currency <> p_fee_currency
           OR v_existing.executed_at <> p_executed_at
           OR v_accounting.contract_multiplier <> p_contract_multiplier
           OR v_accounting.price_fx_to_base <> p_price_fx_to_base
           OR v_accounting.fee_fx_to_base <> p_fee_fx_to_base THEN
            RAISE EXCEPTION 'conflicting or incomplete duplicate paper fill';
        END IF;
        IF NOT nexora.verify_paper_accounting_audit(v_order.portfolio_id) THEN
            RAISE EXCEPTION 'paper accounting audit chain is invalid';
        END IF;
        RETURN p_fill_id;
    END IF;

    SELECT * INTO v_account
      FROM nexora.paper_accounting_accounts
     WHERE tenant_id=v_tenant AND portfolio_id=v_order.portfolio_id
     FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'paper accounting account is not initialized';
    END IF;
    IF NOT nexora.verify_paper_accounting_audit(v_order.portfolio_id) THEN
        RAISE EXCEPTION 'paper accounting audit chain is invalid';
    END IF;
    IF v_account.last_executed_at IS NOT NULL
       AND p_executed_at < v_account.last_executed_at THEN
        RAISE EXCEPTION 'paper fill timestamps must be monotonic';
    END IF;
    IF v_order.order_status NOT IN ('pending','accepted','partially_filled') THEN
        RAISE EXCEPTION 'terminal paper order cannot accept fills';
    END IF;
    SELECT COALESCE(sum(executed_quantity),0) INTO v_filled
      FROM nexora.paper_fills
     WHERE tenant_id=v_tenant AND order_id=p_order_id;
    IF v_filled + p_executed_quantity > v_order.quantity THEN
        RAISE EXCEPTION 'paper fill would overfill order';
    END IF;

    SELECT * INTO v_position
      FROM nexora.paper_accounting_positions
     WHERE tenant_id=v_tenant AND portfolio_id=v_order.portfolio_id
       AND instrument_id=v_order.instrument_id
     FOR UPDATE;
    IF FOUND THEN
        v_old_qty := v_position.quantity;
        v_old_cost := v_position.average_cost_base;
    END IF;

    v_signed_qty := CASE WHEN v_order.side='buy'
                         THEN p_executed_quantity ELSE -p_executed_quantity END;
    v_unit_cost := p_execution_price * p_contract_multiplier * p_price_fx_to_base;
    v_fee_base := p_fee_amount * p_fee_fx_to_base;
    v_cash_delta := -v_signed_qty * v_unit_cost - v_fee_base;
    v_new_qty := v_old_qty + v_signed_qty;

    IF abs(v_old_qty) <= 0.000000000001 THEN
        v_average_cost := v_unit_cost;
    ELSIF v_old_qty * v_signed_qty > 0 THEN
        v_average_cost := (
            abs(v_old_qty) * v_old_cost + abs(v_signed_qty) * v_unit_cost
        ) / (abs(v_old_qty) + abs(v_signed_qty));
    ELSE
        v_closed := least(abs(v_old_qty), abs(v_signed_qty));
        v_realized := v_closed * (v_unit_cost - v_old_cost)
                      * CASE WHEN v_old_qty > 0 THEN 1 ELSE -1 END;
        IF abs(v_new_qty) <= 0.000000000001 THEN
            v_new_qty := 0;
            v_average_cost := 0;
        ELSIF v_old_qty * v_new_qty < 0 THEN
            v_average_cost := v_unit_cost;
        ELSE
            v_average_cost := v_old_cost;
        END IF;
    END IF;

    INSERT INTO nexora.paper_fills(
        tenant_id,fill_id,order_id,execution_price,executed_quantity,
        fee_amount,fee_currency,executed_at
    ) VALUES (
        v_tenant,p_fill_id,p_order_id,p_execution_price,p_executed_quantity,
        p_fee_amount,upper(trim(p_fee_currency)),p_executed_at
    );

    v_payload := jsonb_build_object(
        'fill_id',p_fill_id,'order_id',p_order_id,'portfolio_id',v_order.portfolio_id,
        'instrument_id',v_order.instrument_id,'side',v_order.side,
        'execution_price',p_execution_price,'executed_quantity',p_executed_quantity,
        'fee_amount',p_fee_amount,'fee_currency',upper(trim(p_fee_currency)),
        'executed_at',p_executed_at,'base_currency',v_account.base_currency,
        'contract_multiplier',p_contract_multiplier,'price_fx_to_base',p_price_fx_to_base,
        'fee_fx_to_base',p_fee_fx_to_base,'fee_base',v_fee_base,
        'cash_delta_base',v_cash_delta,'realized_pnl_delta_base',v_realized,
        'position_quantity_after',v_new_qty,'average_cost_after_base',v_average_cost
    );
    v_previous_hash := v_account.audit_head_hash;
    v_event_hash := encode(digest(convert_to(
        v_previous_hash || ':' || p_fill_id::text || ':' || v_payload::text,
        'UTF8'), 'sha256'), 'hex');

    INSERT INTO nexora.paper_accounting_fills(
        tenant_id,fill_id,portfolio_id,order_id,base_currency,
        contract_multiplier,price_fx_to_base,fee_fx_to_base,fee_base,
        cash_delta_base,realized_pnl_delta_base,position_quantity_after,
        average_cost_after_base,payload
    ) VALUES (
        v_tenant,p_fill_id,v_order.portfolio_id,p_order_id,v_account.base_currency,
        p_contract_multiplier,p_price_fx_to_base,p_fee_fx_to_base,v_fee_base,
        v_cash_delta,v_realized,v_new_qty,v_average_cost,v_payload
    );
    INSERT INTO nexora.paper_accounting_audit(
        tenant_id,portfolio_id,fill_id,previous_hash,event_hash,payload
    ) VALUES (
        v_tenant,v_order.portfolio_id,p_fill_id,v_previous_hash,v_event_hash,v_payload
    );

    IF abs(v_new_qty) <= 0.000000000001 THEN
        DELETE FROM nexora.paper_accounting_positions
         WHERE tenant_id=v_tenant AND portfolio_id=v_order.portfolio_id
           AND instrument_id=v_order.instrument_id;
    ELSE
        INSERT INTO nexora.paper_accounting_positions(
            tenant_id,portfolio_id,instrument_id,quantity,average_cost_base,updated_at
        ) VALUES (
            v_tenant,v_order.portfolio_id,v_order.instrument_id,v_new_qty,v_average_cost,clock_timestamp()
        )
        ON CONFLICT (tenant_id,portfolio_id,instrument_id) DO UPDATE
           SET quantity=EXCLUDED.quantity,
               average_cost_base=EXCLUDED.average_cost_base,
               updated_at=clock_timestamp();
    END IF;

    UPDATE nexora.paper_accounting_accounts
       SET cash_base=cash_base+v_cash_delta,
           realized_pnl_base=realized_pnl_base+v_realized,
           fees_paid_base=fees_paid_base+v_fee_base,
           last_executed_at=p_executed_at,
           audit_head_hash=v_event_hash,
           updated_at=clock_timestamp()
     WHERE tenant_id=v_tenant AND portfolio_id=v_order.portfolio_id;

    v_new_status := CASE WHEN v_filled+p_executed_quantity >= v_order.quantity
                         THEN 'filled' ELSE 'partially_filled' END;
    UPDATE nexora.paper_orders
       SET order_status=v_new_status, updated_at=clock_timestamp()
     WHERE tenant_id=v_tenant AND order_id=p_order_id;
    RETURN p_fill_id;
END;
$$;

-- Functions execute with caller privileges and preserve forced tenant RLS.
 THEN
        RAISE EXCEPTION 'invalid paper fill accounting parameters';
    END IF;

    SELECT * INTO v_order
      FROM nexora.paper_orders
     WHERE tenant_id=v_tenant AND order_id=p_order_id
     FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'paper order not found';
    END IF;

    SELECT * INTO v_existing
      FROM nexora.paper_fills
     WHERE tenant_id=v_tenant AND fill_id=p_fill_id;
    IF FOUND THEN
        SELECT * INTO v_accounting
          FROM nexora.paper_accounting_fills
         WHERE tenant_id=v_tenant AND fill_id=p_fill_id;
        IF NOT FOUND
           OR v_existing.order_id <> p_order_id
           OR v_existing.execution_price <> p_execution_price
           OR v_existing.executed_quantity <> p_executed_quantity
           OR v_existing.fee_amount <> p_fee_amount
           OR v_existing.fee_currency <> p_fee_currency
           OR v_existing.executed_at <> p_executed_at
           OR v_accounting.contract_multiplier <> p_contract_multiplier
           OR v_accounting.price_fx_to_base <> p_price_fx_to_base
           OR v_accounting.fee_fx_to_base <> p_fee_fx_to_base THEN
            RAISE EXCEPTION 'conflicting or incomplete duplicate paper fill';
        END IF;
        IF NOT nexora.verify_paper_accounting_audit(v_order.portfolio_id) THEN
            RAISE EXCEPTION 'paper accounting audit chain is invalid';
        END IF;
        RETURN p_fill_id;
    END IF;

    SELECT * INTO v_account
      FROM nexora.paper_accounting_accounts
     WHERE tenant_id=v_tenant AND portfolio_id=v_order.portfolio_id
     FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'paper accounting account is not initialized';
    END IF;
    IF NOT nexora.verify_paper_accounting_audit(v_order.portfolio_id) THEN
        RAISE EXCEPTION 'paper accounting audit chain is invalid';
    END IF;
    IF v_account.last_executed_at IS NOT NULL
       AND p_executed_at < v_account.last_executed_at THEN
        RAISE EXCEPTION 'paper fill timestamps must be monotonic';
    END IF;
    IF v_order.order_status NOT IN ('pending','accepted','partially_filled') THEN
        RAISE EXCEPTION 'terminal paper order cannot accept fills';
    END IF;
    SELECT COALESCE(sum(executed_quantity),0) INTO v_filled
      FROM nexora.paper_fills
     WHERE tenant_id=v_tenant AND order_id=p_order_id;
    IF v_filled + p_executed_quantity > v_order.quantity THEN
        RAISE EXCEPTION 'paper fill would overfill order';
    END IF;

    SELECT * INTO v_position
      FROM nexora.paper_accounting_positions
     WHERE tenant_id=v_tenant AND portfolio_id=v_order.portfolio_id
       AND instrument_id=v_order.instrument_id
     FOR UPDATE;
    IF FOUND THEN
        v_old_qty := v_position.quantity;
        v_old_cost := v_position.average_cost_base;
    END IF;

    v_signed_qty := CASE WHEN v_order.side='buy'
                         THEN p_executed_quantity ELSE -p_executed_quantity END;
    v_unit_cost := p_execution_price * p_contract_multiplier * p_price_fx_to_base;
    v_fee_base := p_fee_amount * p_fee_fx_to_base;
    v_cash_delta := -v_signed_qty * v_unit_cost - v_fee_base;
    v_new_qty := v_old_qty + v_signed_qty;

    IF abs(v_old_qty) <= 0.000000000001 THEN
        v_average_cost := v_unit_cost;
    ELSIF v_old_qty * v_signed_qty > 0 THEN
        v_average_cost := (
            abs(v_old_qty) * v_old_cost + abs(v_signed_qty) * v_unit_cost
        ) / (abs(v_old_qty) + abs(v_signed_qty));
    ELSE
        v_closed := least(abs(v_old_qty), abs(v_signed_qty));
        v_realized := v_closed * (v_unit_cost - v_old_cost)
                      * CASE WHEN v_old_qty > 0 THEN 1 ELSE -1 END;
        IF abs(v_new_qty) <= 0.000000000001 THEN
            v_new_qty := 0;
            v_average_cost := 0;
        ELSIF v_old_qty * v_new_qty < 0 THEN
            v_average_cost := v_unit_cost;
        ELSE
            v_average_cost := v_old_cost;
        END IF;
    END IF;

    INSERT INTO nexora.paper_fills(
        tenant_id,fill_id,order_id,execution_price,executed_quantity,
        fee_amount,fee_currency,executed_at
    ) VALUES (
        v_tenant,p_fill_id,p_order_id,p_execution_price,p_executed_quantity,
        p_fee_amount,upper(trim(p_fee_currency)),p_executed_at
    );

    v_payload := jsonb_build_object(
        'fill_id',p_fill_id,'order_id',p_order_id,'portfolio_id',v_order.portfolio_id,
        'instrument_id',v_order.instrument_id,'side',v_order.side,
        'execution_price',p_execution_price,'executed_quantity',p_executed_quantity,
        'fee_amount',p_fee_amount,'fee_currency',upper(trim(p_fee_currency)),
        'executed_at',p_executed_at,'base_currency',v_account.base_currency,
        'contract_multiplier',p_contract_multiplier,'price_fx_to_base',p_price_fx_to_base,
        'fee_fx_to_base',p_fee_fx_to_base,'fee_base',v_fee_base,
        'cash_delta_base',v_cash_delta,'realized_pnl_delta_base',v_realized,
        'position_quantity_after',v_new_qty,'average_cost_after_base',v_average_cost
    );
    v_previous_hash := v_account.audit_head_hash;
    v_event_hash := encode(digest(convert_to(
        v_previous_hash || ':' || p_fill_id::text || ':' || v_payload::text,
        'UTF8'), 'sha256'), 'hex');

    INSERT INTO nexora.paper_accounting_fills(
        tenant_id,fill_id,portfolio_id,order_id,base_currency,
        contract_multiplier,price_fx_to_base,fee_fx_to_base,fee_base,
        cash_delta_base,realized_pnl_delta_base,position_quantity_after,
        average_cost_after_base,payload
    ) VALUES (
        v_tenant,p_fill_id,v_order.portfolio_id,p_order_id,v_account.base_currency,
        p_contract_multiplier,p_price_fx_to_base,p_fee_fx_to_base,v_fee_base,
        v_cash_delta,v_realized,v_new_qty,v_average_cost,v_payload
    );
    INSERT INTO nexora.paper_accounting_audit(
        tenant_id,portfolio_id,fill_id,previous_hash,event_hash,payload
    ) VALUES (
        v_tenant,v_order.portfolio_id,p_fill_id,v_previous_hash,v_event_hash,v_payload
    );

    IF abs(v_new_qty) <= 0.000000000001 THEN
        DELETE FROM nexora.paper_accounting_positions
         WHERE tenant_id=v_tenant AND portfolio_id=v_order.portfolio_id
           AND instrument_id=v_order.instrument_id;
    ELSE
        INSERT INTO nexora.paper_accounting_positions(
            tenant_id,portfolio_id,instrument_id,quantity,average_cost_base,updated_at
        ) VALUES (
            v_tenant,v_order.portfolio_id,v_order.instrument_id,v_new_qty,v_average_cost,clock_timestamp()
        )
        ON CONFLICT (tenant_id,portfolio_id,instrument_id) DO UPDATE
           SET quantity=EXCLUDED.quantity,
               average_cost_base=EXCLUDED.average_cost_base,
               updated_at=clock_timestamp();
    END IF;

    UPDATE nexora.paper_accounting_accounts
       SET cash_base=cash_base+v_cash_delta,
           realized_pnl_base=realized_pnl_base+v_realized,
           fees_paid_base=fees_paid_base+v_fee_base,
           last_executed_at=p_executed_at,
           audit_head_hash=v_event_hash,
           updated_at=clock_timestamp()
     WHERE tenant_id=v_tenant AND portfolio_id=v_order.portfolio_id;

    v_new_status := CASE WHEN v_filled+p_executed_quantity >= v_order.quantity
                         THEN 'filled' ELSE 'partially_filled' END;
    UPDATE nexora.paper_orders
       SET order_status=v_new_status, updated_at=clock_timestamp()
     WHERE tenant_id=v_tenant AND order_id=p_order_id;
    RETURN p_fill_id;
END;
$$;

-- Functions execute with caller privileges and preserve forced tenant RLS.
