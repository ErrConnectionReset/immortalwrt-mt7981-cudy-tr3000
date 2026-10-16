#!/bin/sh

TAG='mwan3-mode'
INIT='/etc/init.d/mwan3'
CONFIG='/etc/config/mwan3'


log_msg() {
    logger -t "$TAG" "$*" 2>/dev/null || true
}


die() {
    log_msg "ERROR: $*"
    echo "ERROR: $*" >&2
    exit 1
}


uci_get() {
    uci -q get "$1" 2>/dev/null || true
}


list_sections() {
    TYPE="$1"

    uci -q show mwan3 2>/dev/null |
        sed -n "s/^mwan3\.\([^.=]*\)=${TYPE}$/\1/p"
}


# ============================================================
# Policy classifier
#
# Classification is based on actual mwan3 structure, not names.
#
# balance:
#   >= 2 members
#   all members have the same metric
#
# failover:
#   >= 2 members
#   multiple metrics
#   no metric level contains multiple members
#
# hybrid:
#   multiple metrics and at least one metric level has multiple
#   members
#
# unknown:
#   incomplete / mixed-family / invalid policy
#
# Globals returned:
#   POLICY_CLASS
#   POLICY_FAMILY
#   POLICY_SIGNATURE
# ============================================================

classify_policy() {
    POLICY="$1"

    POLICY_CLASS='unknown'
    POLICY_FAMILY=''
    POLICY_SIGNATURE=''

    [ "$(uci_get "mwan3.${POLICY}")" = "policy" ] ||
        return 0

    MEMBERS="$(uci_get "mwan3.${POLICY}.use_member")"

    [ -n "$MEMBERS" ] ||
        return 0

    MEMBER_COUNT=0
    METRIC_COUNT=0
    METRICS=''
    IFACES=''
    HAS_SHARED_METRIC=0

    for MEMBER in $MEMBERS; do

        [ "$(uci_get "mwan3.${MEMBER}")" = "member" ] ||
            return 0

        IFACE="$(uci_get "mwan3.${MEMBER}.interface")"

        [ -n "$IFACE" ] ||
            return 0

        FAMILY="$(uci_get "mwan3.${IFACE}.family")"

        case "$FAMILY" in
            ipv4|ipv6)
                ;;
            *)
                return 0
                ;;
        esac

        if [ -z "$POLICY_FAMILY" ]; then
            POLICY_FAMILY="$FAMILY"
        elif [ "$POLICY_FAMILY" != "$FAMILY" ]; then
            POLICY_FAMILY=''
            return 0
        fi

        METRIC="$(uci_get "mwan3.${MEMBER}.metric")"
        [ -n "$METRIC" ] || METRIC='1'

        case " $METRICS " in
            *" $METRIC "*)
                HAS_SHARED_METRIC=1
                ;;
            *)
                METRICS="$METRICS $METRIC"
                METRIC_COUNT=$((METRIC_COUNT + 1))
                ;;
        esac

        IFACES="$IFACES $IFACE"
        MEMBER_COUNT=$((MEMBER_COUNT + 1))
    done

    [ "$MEMBER_COUNT" -ge 2 ] ||
        return 0

    POLICY_SIGNATURE="$(
        printf '%s\n' $IFACES |
            sort -u |
            tr '\n' ',' |
            sed 's/,$//'
    )"

    if [ "$METRIC_COUNT" -eq 1 ]; then
        POLICY_CLASS='balance'

    elif [ "$METRIC_COUNT" -gt 1 ] &&
         [ "$HAS_SHARED_METRIC" -eq 0 ]; then
        POLICY_CLASS='failover'

    else
        POLICY_CLASS='hybrid'
    fi
}


# ============================================================
# Detect one unambiguous default rule for one address family.
#
# We deliberately do NOT rely on section names such as:
#   default_rule_v4
#   default_rule_v6
#
# Globals returned:
#   RULE_NAME
#   RULE_STATE
#
# States:
#   ready
#   no-rule
#   ambiguous-rule
# ============================================================

detect_default_rule() {
    WANT_FAMILY="$1"

    RULE_NAME=''
    RULE_STATE='no-rule'
    COUNT=0

    for RULE in $(list_sections rule); do

        FAMILY="$(uci_get "mwan3.${RULE}.family")"
        DEST="$(uci_get "mwan3.${RULE}.dest_ip")"

        case "$WANT_FAMILY" in
            ipv4)
                [ "$DEST" = "0.0.0.0/0" ] || continue

                case "$FAMILY" in
                    ''|ipv4)
                        ;;
                    *)
                        continue
                        ;;
                esac
                ;;

            ipv6)
                [ "$DEST" = "::/0" ] || continue

                case "$FAMILY" in
                    ''|ipv6)
                        ;;
                    *)
                        continue
                        ;;
                esac
                ;;

            *)
                return 0
                ;;
        esac

        COUNT=$((COUNT + 1))
        RULE_NAME="$RULE"
    done

    if [ "$COUNT" -eq 1 ]; then
        RULE_STATE='ready'

    elif [ "$COUNT" -gt 1 ]; then
        RULE_NAME=''
        RULE_STATE='ambiguous-rule'
    fi
}


# ============================================================
# Locate the unique opposite-mode policy sharing the same
# address family and interface set.
#
# Globals returned:
#   COUNTERPART_NAME
#   COUNTERPART_COUNT
# ============================================================

find_counterpart() {
    WANT_CLASS="$1"
    WANT_FAMILY="$2"
    WANT_SIGNATURE="$3"
    EXCLUDE="$4"

    COUNTERPART_NAME=''
    COUNTERPART_COUNT=0

    for POLICY in $(list_sections policy); do

        [ "$POLICY" != "$EXCLUDE" ] ||
            continue

        classify_policy "$POLICY"

        [ "$POLICY_CLASS" = "$WANT_CLASS" ] ||
            continue

        [ "$POLICY_FAMILY" = "$WANT_FAMILY" ] ||
            continue

        [ "$POLICY_SIGNATURE" = "$WANT_SIGNATURE" ] ||
            continue

        COUNTERPART_COUNT=$((COUNTERPART_COUNT + 1))
        COUNTERPART_NAME="$POLICY"
    done
}


# ============================================================
# Discover one failover/balance pair.
#
# Preference:
#
# 1. If the current default policy itself can be classified,
#    use it as an anchor and find its structural counterpart.
#
# 2. Otherwise scan all policies and require exactly one
#    structural pair.
#
# This lets arbitrary policy names work while refusing to guess
# when several equally valid pairs exist.
#
# Globals returned:
#   PAIR_FAILOVER
#   PAIR_BALANCE
#   PAIR_STATE
# ============================================================

discover_policy_pair() {
    WANT_FAMILY="$1"
    RULE="$2"

    PAIR_FAILOVER=''
    PAIR_BALANCE=''
    PAIR_STATE='no-pair'

    CURRENT_POLICY="$(uci_get "mwan3.${RULE}.use_policy")"

    if [ -n "$CURRENT_POLICY" ]; then

        classify_policy "$CURRENT_POLICY"

        CURRENT_CLASS="$POLICY_CLASS"
        CURRENT_FAMILY="$POLICY_FAMILY"
        CURRENT_SIGNATURE="$POLICY_SIGNATURE"

        if [ "$CURRENT_FAMILY" = "$WANT_FAMILY" ]; then

            case "$CURRENT_CLASS" in
                failover)
                    find_counterpart \
                        balance \
                        "$WANT_FAMILY" \
                        "$CURRENT_SIGNATURE" \
                        "$CURRENT_POLICY"

                    if [ "$COUNTERPART_COUNT" -eq 1 ]; then
                        PAIR_FAILOVER="$CURRENT_POLICY"
                        PAIR_BALANCE="$COUNTERPART_NAME"
                        PAIR_STATE='ready'
                        return 0
                    elif [ "$COUNTERPART_COUNT" -gt 1 ]; then
                        PAIR_STATE='ambiguous-pair'
                        return 0
                    fi
                    ;;

                balance)
                    find_counterpart \
                        failover \
                        "$WANT_FAMILY" \
                        "$CURRENT_SIGNATURE" \
                        "$CURRENT_POLICY"

                    if [ "$COUNTERPART_COUNT" -eq 1 ]; then
                        PAIR_FAILOVER="$COUNTERPART_NAME"
                        PAIR_BALANCE="$CURRENT_POLICY"
                        PAIR_STATE='ready'
                        return 0
                    elif [ "$COUNTERPART_COUNT" -gt 1 ]; then
                        PAIR_STATE='ambiguous-pair'
                        return 0
                    fi
                    ;;
            esac
        fi
    fi


    # --------------------------------------------------------
    # No usable current-policy anchor.
    # Search globally, but accept only one unambiguous pair.
    # --------------------------------------------------------

    PAIR_COUNT=0
    FOUND_FAIL=''
    FOUND_BAL=''

    for FAIL_POLICY in $(list_sections policy); do

        classify_policy "$FAIL_POLICY"

        [ "$POLICY_CLASS" = "failover" ] ||
            continue

        [ "$POLICY_FAMILY" = "$WANT_FAMILY" ] ||
            continue

        FAIL_SIGNATURE="$POLICY_SIGNATURE"

        for BAL_POLICY in $(list_sections policy); do

            [ "$BAL_POLICY" != "$FAIL_POLICY" ] ||
                continue

            classify_policy "$BAL_POLICY"

            [ "$POLICY_CLASS" = "balance" ] ||
                continue

            [ "$POLICY_FAMILY" = "$WANT_FAMILY" ] ||
                continue

            [ "$POLICY_SIGNATURE" = "$FAIL_SIGNATURE" ] ||
                continue

            PAIR_COUNT=$((PAIR_COUNT + 1))
            FOUND_FAIL="$FAIL_POLICY"
            FOUND_BAL="$BAL_POLICY"
        done
    done

    if [ "$PAIR_COUNT" -eq 1 ]; then
        PAIR_FAILOVER="$FOUND_FAIL"
        PAIR_BALANCE="$FOUND_BAL"
        PAIR_STATE='ready'

    elif [ "$PAIR_COUNT" -gt 1 ]; then
        PAIR_STATE='ambiguous-pair'
    fi
}


# ============================================================
# Count sticky rules which are currently coupled to the default
# rule's selected mode.
#
# This generalizes the old hard-coded "https" behavior:
#
#   - rule must be sticky
#   - rule must currently use the same mode policy as default
#   - unrelated custom rules remain untouched
# ============================================================

count_followers() {
    WANT_FAMILY="$1"
    DEFAULT_RULE="$2"
    FAIL_POLICY="$3"
    BAL_POLICY="$4"

    FOLLOWER_COUNT=0

    SOURCE_POLICY="$(
        uci_get "mwan3.${DEFAULT_RULE}.use_policy"
    )"

    case "$SOURCE_POLICY" in
        "$FAIL_POLICY"|"$BAL_POLICY")
            ;;
        *)
            echo 0
            return 0
            ;;
    esac

    for RULE in $(list_sections rule); do

        [ "$RULE" != "$DEFAULT_RULE" ] ||
            continue

        STICKY="$(uci_get "mwan3.${RULE}.sticky")"

        case "$STICKY" in
            1|yes|true)
                ;;
            *)
                continue
                ;;
        esac

        FAMILY="$(uci_get "mwan3.${RULE}.family")"

        if [ -n "$FAMILY" ] &&
           [ "$FAMILY" != "$WANT_FAMILY" ]; then
            continue
        fi

        RULE_POLICY="$(
            uci_get "mwan3.${RULE}.use_policy"
        )"

        [ "$RULE_POLICY" = "$SOURCE_POLICY" ] ||
            continue

        FOLLOWER_COUNT=$((FOLLOWER_COUNT + 1))
    done

    echo "$FOLLOWER_COUNT"
}


# ============================================================
# Full discovery
# ============================================================

discover_all() {
    AVAILABLE='no'
    SERVICE_STATE='unavailable'
    READY='no'
    PARTIAL='no'
    MODE='unconfigured'
    REASON=''

    V4_STATE='unavailable'
    V4_RULE=''
    V4_FAIL=''
    V4_BAL=''
    V4_FOLLOWERS='0'

    V6_STATE='unavailable'
    V6_RULE=''
    V6_FAIL=''
    V6_BAL=''
    V6_FOLLOWERS='0'


    command -v uci >/dev/null 2>&1 || {
        REASON='uci-missing'
        return 0
    }

    [ -f "$CONFIG" ] || {
        REASON='config-missing'
        return 0
    }

    [ -x "$INIT" ] || {
        REASON='backend-missing'
        return 0
    }

    AVAILABLE='yes'

    if "$INIT" running >/dev/null 2>&1; then
        SERVICE_STATE='running'
    else
        SERVICE_STATE='stopped'
    fi


    # IPv4 ---------------------------------------------------

    detect_default_rule ipv4

    V4_RULE="$RULE_NAME"
    V4_STATE="$RULE_STATE"

    if [ "$RULE_STATE" = "ready" ]; then

        discover_policy_pair ipv4 "$RULE_NAME"

        V4_FAIL="$PAIR_FAILOVER"
        V4_BAL="$PAIR_BALANCE"
        V4_STATE="$PAIR_STATE"

        if [ "$V4_STATE" = "ready" ]; then
            V4_FOLLOWERS="$(
                count_followers \
                    ipv4 \
                    "$V4_RULE" \
                    "$V4_FAIL" \
                    "$V4_BAL"
            )"
        fi
    fi


    # IPv6 ---------------------------------------------------

    detect_default_rule ipv6

    V6_RULE="$RULE_NAME"
    V6_STATE="$RULE_STATE"

    if [ "$RULE_STATE" = "ready" ]; then

        discover_policy_pair ipv6 "$RULE_NAME"

        V6_FAIL="$PAIR_FAILOVER"
        V6_BAL="$PAIR_BALANCE"
        V6_STATE="$PAIR_STATE"

        if [ "$V6_STATE" = "ready" ]; then
            V6_FOLLOWERS="$(
                count_followers \
                    ipv6 \
                    "$V6_RULE" \
                    "$V6_FAIL" \
                    "$V6_BAL"
            )"
        fi
    fi


    V4_READY=0
    V6_READY=0

    [ "$V4_STATE" = "ready" ] &&
        V4_READY=1

    [ "$V6_STATE" = "ready" ] &&
        V6_READY=1


    if [ "$V4_READY" -eq 0 ] &&
       [ "$V6_READY" -eq 0 ]; then

        READY='no'
        MODE='unconfigured'
        return 0
    fi


    READY='yes'

    if [ "$V4_READY" -ne "$V6_READY" ]; then
        PARTIAL='yes'
    fi


    V4_MODE=''
    V6_MODE=''

    if [ "$V4_READY" -eq 1 ]; then

        CURRENT="$(
            uci_get "mwan3.${V4_RULE}.use_policy"
        )"

        if [ "$CURRENT" = "$V4_FAIL" ]; then
            V4_MODE='failover'
        elif [ "$CURRENT" = "$V4_BAL" ]; then
            V4_MODE='balance'
        else
            V4_MODE='custom'
        fi
    fi


    if [ "$V6_READY" -eq 1 ]; then

        CURRENT="$(
            uci_get "mwan3.${V6_RULE}.use_policy"
        )"

        if [ "$CURRENT" = "$V6_FAIL" ]; then
            V6_MODE='failover'
        elif [ "$CURRENT" = "$V6_BAL" ]; then
            V6_MODE='balance'
        else
            V6_MODE='custom'
        fi
    fi


    if [ "$V4_READY" -eq 1 ] &&
       [ "$V6_READY" -eq 1 ]; then

        if [ "$V4_MODE" = "$V6_MODE" ] &&
           { [ "$V4_MODE" = "failover" ] ||
             [ "$V4_MODE" = "balance" ]; }; then

            MODE="$V4_MODE"

        else
            MODE='mixed'
        fi

    elif [ "$V4_READY" -eq 1 ]; then

        case "$V4_MODE" in
            failover|balance)
                MODE="$V4_MODE"
                ;;
            *)
                MODE='mixed'
                ;;
        esac

    else

        case "$V6_MODE" in
            failover|balance)
                MODE="$V6_MODE"
                ;;
            *)
                MODE='mixed'
                ;;
        esac
    fi
}


# ============================================================
# Stable machine-readable status protocol.
#
# Values here are UCI section identifiers / fixed enum values,
# so KEY=value is sufficient and avoids requiring jq/jsonfilter.
# ============================================================

show_status() {
    discover_all

    echo "Protocol=2"
    echo "Available=$AVAILABLE"
    echo "Ready=$READY"
    echo "Partial=$PARTIAL"
    echo "Service=$SERVICE_STATE"
    echo "Mode=$MODE"
    echo "Reason=$REASON"

    echo "IPv4State=$V4_STATE"
    echo "IPv4Rule=$V4_RULE"
    echo "IPv4Failover=$V4_FAIL"
    echo "IPv4Balance=$V4_BAL"
    echo "IPv4Followers=$V4_FOLLOWERS"

    echo "IPv6State=$V6_STATE"
    echo "IPv6Rule=$V6_RULE"
    echo "IPv6Failover=$V6_FAIL"
    echo "IPv6Balance=$V6_BAL"
    echo "IPv6Followers=$V6_FOLLOWERS"
}


# ============================================================
# Rollback support
# ============================================================

BACKUP_DATA=''


backup_rule() {
    RULE="$1"

    OLD_POLICY="$(
        uci_get "mwan3.${RULE}.use_policy"
    )"

    BACKUP_DATA="${BACKUP_DATA}${RULE}|${OLD_POLICY}
"
}


restore_backup() {
    printf '%s' "$BACKUP_DATA" |
    while IFS='|' read -r RULE OLD_POLICY; do

        [ -n "$RULE" ] ||
            continue

        if [ -n "$OLD_POLICY" ]; then
            uci set \
                "mwan3.${RULE}.use_policy=${OLD_POLICY}" \
                >/dev/null 2>&1 || true
        else
            uci -q delete \
                "mwan3.${RULE}.use_policy" \
                >/dev/null 2>&1 || true
        fi

    done

    uci commit mwan3 >/dev/null 2>&1
}


# ============================================================
# Apply sticky follower rules which are currently coupled to
# the source mode.
# ============================================================

apply_followers() {
    WANT_FAMILY="$1"
    DEFAULT_RULE="$2"
    SOURCE_POLICY="$3"
    TARGET_POLICY="$4"

    case "$SOURCE_POLICY" in
        '')
            return 0
            ;;
    esac

    for RULE in $(list_sections rule); do

        [ "$RULE" != "$DEFAULT_RULE" ] ||
            continue

        STICKY="$(uci_get "mwan3.${RULE}.sticky")"

        case "$STICKY" in
            1|yes|true)
                ;;
            *)
                continue
                ;;
        esac

        FAMILY="$(uci_get "mwan3.${RULE}.family")"

        if [ -n "$FAMILY" ] &&
           [ "$FAMILY" != "$WANT_FAMILY" ]; then
            continue
        fi

        CURRENT="$(
            uci_get "mwan3.${RULE}.use_policy"
        )"

        [ "$CURRENT" = "$SOURCE_POLICY" ] ||
            continue

        backup_rule "$RULE"

        uci set \
            "mwan3.${RULE}.use_policy=${TARGET_POLICY}" ||
            return 1
    done

    return 0
}


# ============================================================
# Apply mode
# ============================================================

apply_mode() {
    TARGET_MODE="$1"

    discover_all

    [ "$AVAILABLE" = "yes" ] ||
        die "mwan3 backend is not available"

    [ "$READY" = "yes" ] ||
        die "no safe failover/load-balancing mapping could be detected"

    case "$TARGET_MODE" in
        failover|balance)
            ;;
        *)
            die "invalid target mode: $TARGET_MODE"
            ;;
    esac


    BACKUP_DATA=''
    CHANGED=0


    # IPv4 ---------------------------------------------------

    if [ "$V4_STATE" = "ready" ]; then

        SOURCE="$(
            uci_get "mwan3.${V4_RULE}.use_policy"
        )"

        if [ "$TARGET_MODE" = "failover" ]; then
            TARGET="$V4_FAIL"
        else
            TARGET="$V4_BAL"
        fi

        [ "$(uci_get "mwan3.${TARGET}")" = "policy" ] ||
            die "IPv4 target policy disappeared during apply"

        backup_rule "$V4_RULE"

        if ! uci set \
            "mwan3.${V4_RULE}.use_policy=${TARGET}"; then

            uci revert mwan3 >/dev/null 2>&1 || true
            die "failed to update IPv4 default rule"
        fi

        if [ "$SOURCE" = "$V4_FAIL" ] ||
           [ "$SOURCE" = "$V4_BAL" ]; then

            if ! apply_followers \
                ipv4 \
                "$V4_RULE" \
                "$SOURCE" \
                "$TARGET"; then

                uci revert mwan3 >/dev/null 2>&1 || true
                die "failed to update IPv4 sticky follower rules"
            fi
        fi

        CHANGED=$((CHANGED + 1))
    fi


    # IPv6 ---------------------------------------------------

    if [ "$V6_STATE" = "ready" ]; then

        SOURCE="$(
            uci_get "mwan3.${V6_RULE}.use_policy"
        )"

        if [ "$TARGET_MODE" = "failover" ]; then
            TARGET="$V6_FAIL"
        else
            TARGET="$V6_BAL"
        fi

        [ "$(uci_get "mwan3.${TARGET}")" = "policy" ] ||
            die "IPv6 target policy disappeared during apply"

        backup_rule "$V6_RULE"

        if ! uci set \
            "mwan3.${V6_RULE}.use_policy=${TARGET}"; then

            uci revert mwan3 >/dev/null 2>&1 || true
            die "failed to update IPv6 default rule"
        fi

        if [ "$SOURCE" = "$V6_FAIL" ] ||
           [ "$SOURCE" = "$V6_BAL" ]; then

            if ! apply_followers \
                ipv6 \
                "$V6_RULE" \
                "$SOURCE" \
                "$TARGET"; then

                uci revert mwan3 >/dev/null 2>&1 || true
                die "failed to update IPv6 sticky follower rules"
            fi
        fi

        CHANGED=$((CHANGED + 1))
    fi


    [ "$CHANGED" -gt 0 ] ||
        die "nothing can be changed safely"


    SERVICE_WAS_RUNNING=0

    if "$INIT" running >/dev/null 2>&1; then
        SERVICE_WAS_RUNNING=1
    fi


    if ! uci commit mwan3; then

        uci revert mwan3 >/dev/null 2>&1 || true
        die "failed to commit mwan3 configuration"
    fi


    # --------------------------------------------------------
    # Verify committed default-rule mappings.
    # --------------------------------------------------------

    VERIFY_OK=1

    if [ "$V4_STATE" = "ready" ]; then

        if [ "$TARGET_MODE" = "failover" ]; then
            EXPECT="$V4_FAIL"
        else
            EXPECT="$V4_BAL"
        fi

        [ "$(uci_get "mwan3.${V4_RULE}.use_policy")" = "$EXPECT" ] ||
            VERIFY_OK=0
    fi

    if [ "$V6_STATE" = "ready" ]; then

        if [ "$TARGET_MODE" = "failover" ]; then
            EXPECT="$V6_FAIL"
        else
            EXPECT="$V6_BAL"
        fi

        [ "$(uci_get "mwan3.${V6_RULE}.use_policy")" = "$EXPECT" ] ||
            VERIFY_OK=0
    fi


    if [ "$VERIFY_OK" -ne 1 ]; then

        restore_backup || true

        if [ "$SERVICE_WAS_RUNNING" -eq 1 ]; then
            "$INIT" restart >/dev/null 2>&1 || true
        fi

        die "verification failed; previous mwan3 configuration was restored"
    fi


    # --------------------------------------------------------
    # Preserve runtime state.
    #
    # If mwan3 was stopped before applying, do NOT start it.
    # --------------------------------------------------------

    if [ "$SERVICE_WAS_RUNNING" -eq 1 ]; then

        if ! "$INIT" restart; then

            if restore_backup; then
                "$INIT" restart >/dev/null 2>&1 || true
                die "mwan3 restart failed; previous configuration was restored"
            else
                die "mwan3 restart failed and automatic rollback also failed"
            fi
        fi

        echo "Result=success"
        echo "ServiceAction=restarted"

    else

        echo "Result=success"
        echo "ServiceAction=stopped-preserved"
    fi


    log_msg "switched to ${TARGET_MODE}"

    show_status
}


usage() {
    cat <<'EOF_USAGE'
Usage:
  mwan3-mode status
  mwan3-mode failover
  mwan3-mode balance

The helper automatically discovers:

  - IPv4 / IPv6 default rules
  - failover policies
  - load-balancing policies
  - structurally matching policy pairs
  - sticky rules coupled to the current default policy

It refuses to guess when the configuration is ambiguous.
EOF_USAGE
}


case "$1" in
    status)
        show_status
        ;;

    failover)
        apply_mode failover
        ;;

    balance)
        apply_mode balance
        ;;

    -h|--help|help|'')
        usage
        ;;

    *)
        usage >&2
        exit 2
        ;;
esac

exit 0
