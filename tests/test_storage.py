"""Storage policies, read the way an operator reads them.

The rule dictionaries below are verbatim from a service-provider vCenter's SPBM — the
policies vSphere ships with plus the ones a Kubernetes install adds. A policy is the
answer to "why does a 50 GB VM occupy 100 GB", so getting the arithmetic wrong is not a
cosmetic bug: quoting "2 copies" for an erasure-coded policy overstates its cost by half.
"""

from __future__ import annotations

import pytest

from zcli_vsphere.storage import Policy

pytestmark = pytest.mark.unit

VSAN_DEFAULT = {
    "hostFailuresToTolerate": "1", "stripeWidth": "1", "forceProvisioning": "False",
    "proportionalCapacity": "0", "cacheReservation": "0",
}
KUBERNETES = {
    "cacheReservation": "0", "checksumDisabled": "False", "forceProvisioning": "False",
    "hostFailuresToTolerate": "1", "iopsLimit": "0", "proportionalCapacity": "0",
    "replicaPreference": "RAID-1 (Mirroring) - Performance", "stripeWidth": "2",
}
STRETCHED_RAID5 = {
    "cacheReservation": "0", "forceProvisioning": "False", "hostFailuresToTolerate": "1",
    "proportionalCapacity": "0",
    "replicaPreference": "RAID-5/6 (Erasure Coding) - Capacity",
    "storageType": "Allflash", "stripeWidth": "1", "subFailuresToTolerate": "1",
}
MANAGEMENT_LARGE = {
    "hostFailuresToTolerate": "2", "proportionalCapacity": "100",
    "replicaPreference": "RAID-1 (Mirroring) - Performance",
}


def labels(policy: Policy) -> list[str]:
    return [text for text, _kind in policy.tags()]


def test_the_default_policy_reads_as_three_facts():
    policy = Policy("vSAN Default Storage Policy", VSAN_DEFAULT)

    assert labels(policy) == ["FTT=1", "RAID-1 · 2 copies", "thin"]
    assert policy.factor == 2.0
    # Rules sitting at their default are left out: a page read to answer "why is this
    # taking so much space" should not have to be scanned past.
    assert "stripe 1" not in labels(policy)
    assert "cache 0%" not in labels(policy)


def test_a_rule_above_its_default_appears():
    assert "stripe 2" in labels(Policy("kubernetes-sp-FTT1", KUBERNETES))


def test_erasure_coding_is_not_quoted_as_copies():
    """FTT=1 under RAID-5 is 3+1 parity, not two whole replicas. Calling it "2 copies"
    would overstate what the VM costs the datastore by half."""
    policy = Policy("vSAN Stretched ESA Default Policy - RAID5", STRETCHED_RAID5)

    assert policy.raid == "RAID-5"
    assert not policy.mirrored
    assert round(policy.factor, 2) == 1.33
    assert labels(policy) == ["FTT=1", "RAID-5 · 1.33× capacity", "site FTT=1", "thin",
                              "all-flash"]

    # The same preference at FTT=2 is RAID-6, which is 4+2.
    raid6 = Policy("x", {**STRETCHED_RAID5, "hostFailuresToTolerate": "2"})
    assert raid6.raid == "RAID-6"
    assert raid6.factor == 1.5


def test_mirroring_is_assumed_when_the_policy_does_not_say():
    """vSAN's own default is mirroring, and the default policy states no preference."""
    policy = Policy("vSAN Default Storage Policy", VSAN_DEFAULT)

    assert policy.raid is None and policy.mirrored
    assert policy.protection() == "RAID-1 · 2 copies"


def test_reservation_is_named_rather_than_shown_as_a_percentage():
    assert "thick" in labels(Policy("Management Storage Policy - Large", MANAGEMENT_LARGE))
    assert "thin" in labels(Policy("x", {**MANAGEMENT_LARGE, "proportionalCapacity": "0"}))
    assert "25% reserved" in labels(
        Policy("x", {**MANAGEMENT_LARGE, "proportionalCapacity": "25"}))


def test_what_trades_away_a_guarantee_is_flagged_as_such():
    """Force provisioning and disabled checksums both buy something at a cost, and the
    cost only shows up later — as a non-compliant object, or as corruption nobody caught.
    """
    policy = Policy("x", {**VSAN_DEFAULT, "forceProvisioning": "True",
                          "checksumDisabled": "True"})

    warned = {text for text, kind in policy.tags() if kind == "warn"}
    assert warned == {"force-provisioned", "checksum off"}


def test_an_empty_policy_says_nothing_rather_than_guessing():
    policy = Policy("VVol No Requirements Policy", {})

    assert labels(policy) == []
    assert policy.factor == 1.0
    assert policy.summary() == "VVol No Requirements Policy"
