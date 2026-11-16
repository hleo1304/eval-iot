-- ============================================================================
-- Eval-IoT — Phase 1 : Trigger PL/pgSQL d'intégrité métier (« anti-piège en diamant »)
-- ============================================================================
-- Le schéma forme un cycle : SCENARIO -> EXECUTION -> DETECTION -> OCCURRENCE_ATTENDUE -> SCENARIO.
-- Ce trigger garantit qu'une détection rattachée à une occurrence attendue (VP)
-- cible exactement le même scénario que son exécution parente.

CREATE OR REPLACE FUNCTION fn_check_detection_scenario()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
DECLARE
    v_scen_exec INTEGER;
    v_scen_occ  INTEGER;
BEGIN
    -- Un Faux Positif (id_occurrence IS NULL) n'a pas d'occurrence à vérifier.
    IF NEW.id_occurrence IS NULL THEN
        RETURN NEW;
    END IF;

    SELECT e.id_scenario
    INTO v_scen_exec
    FROM execution e
    WHERE e.id_execution = NEW.id_execution;

    SELECT oa.id_scenario
    INTO v_scen_occ
    FROM occurrence_attendue oa
    WHERE oa.id_occurrence = NEW.id_occurrence;

    IF v_scen_exec IS DISTINCT FROM v_scen_occ THEN
        RAISE EXCEPTION
            'Incohérence de scénario (piège en diamant) : la détection (exécution %, scénario %) ne peut pas pointer vers l''occurrence % (scénario %).',
            NEW.id_execution, v_scen_exec, NEW.id_occurrence, v_scen_occ
            USING ERRCODE = '23514';
    END IF;

    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS trg_check_detection_scenario ON detection;

CREATE TRIGGER trg_check_detection_scenario
BEFORE INSERT OR UPDATE OF id_execution, id_occurrence
ON detection
FOR EACH ROW
EXECUTE FUNCTION fn_check_detection_scenario();
