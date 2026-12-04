"""The DynamoDB store, ``DynamoStore``, against a scripted boto3 resource (F05-R4, R6, R12, R13;
C7, C9).

``MemoryStore`` is the seam's fake and every route test runs on it; nothing exercised the
DynamoDB half without a real table until now. The fake resource here implements only the
handful of calls the store makes, but it is honest where DynamoDB bites: items pass through
boto3's own ``TypeSerializer``/``TypeDeserializer`` (so numbers come back as ``Decimal`` and a
``float`` is refused, exactly as the live service does), a transaction cancels with the
``CancellationReasons`` shape the store parses, and every error is a real
``botocore.exceptions.ClientError``. No moto (C5).

Where the interface allows, a behaviour is asserted over both stores so the fake the routes
run on and the store production runs on cannot drift apart.
"""

from __future__ import annotations

import copy
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace
from typing import Any

import pytest
from boto3.dynamodb.types import (  # type: ignore[import-untyped]  # pyproject ignores boto3, not boto3.*
    TypeDeserializer,
    TypeSerializer,
)
from botocore.exceptions import ClientError

from opn_api import store as storemod
from opn_api.store import (
    KEY_CHECK,
    KEY_JOB,
    KEY_PROOF_REF,
    KEY_PSEUDONYM,
    KEY_TOKEN,
    CheckLog,
    Claim,
    ConflictError,
    DynamoStore,
    Identity,
    MemoryStore,
    Store,
    TokenRecord,
)

NOW = datetime(2026, 9, 10, 12, 0, 0, tzinfo=UTC)
LATER = NOW + timedelta(minutes=10)
TABLES = {"identities": "opn-identities", "tokens": "opn-tokens", "claims": "opn-claims"}


class TransactionCanceledException(ClientError):  # type: ignore[misc]  # noqa: N818 — boto3's name; untyped base
    """What ``client.exceptions.TransactionCanceledException`` is on a real client."""


def client_error(code: str, operation: str, message: str = "", **extra: Any) -> ClientError:
    return ClientError({"Error": {"Code": code, "Message": message}, **extra}, operation)


def cancelled(reasons: list[dict[str, str]]) -> TransactionCanceledException:
    return TransactionCanceledException(
        {
            "Error": {
                "Code": "TransactionCanceledException",
                "Message": "Transaction cancelled, please refer cancellation reasons",
            },
            "CancellationReasons": reasons,
        },
        "TransactWriteItems",
    )


_serializer = TypeSerializer()
_deserializer = TypeDeserializer()


def through_dynamo(item: dict[str, Any]) -> dict[str, Any]:
    """An item as boto3 would hand it back: numbers are ``Decimal``, floats are refused."""
    wire = {k: _serializer.serialize(v) for k, v in item.items()}
    return {k: _deserializer.deserialize(v) for k, v in wire.items()}


@dataclass
class FakeTable:
    name: str
    key: str
    items: dict[str, dict[str, Any]] = field(default_factory=dict)
    page_size: int = 2
    failure: ClientError | None = None
    calls: list[tuple[str, dict[str, Any]]] = field(default_factory=list)

    def _fail(self, op: str, kwargs: dict[str, Any]) -> None:
        self.calls.append((op, copy.deepcopy(kwargs)))
        if self.failure is not None:
            raise self.failure

    def put_item(self, **kwargs: Any) -> dict[str, Any]:
        self._fail("put_item", kwargs)
        item = through_dynamo(kwargs["Item"])
        condition = kwargs.get("ConditionExpression")
        if condition is not None:  # F40-T3: a draft's version is written once
            assert condition == "attribute_not_exists(#k)", condition
            assert kwargs["ExpressionAttributeNames"] == {"#k": self.key}
            if str(item[self.key]) in self.items:
                raise client_error("ConditionalCheckFailedException", "PutItem")
        self.items[str(item[self.key])] = item
        return {}

    def get_item(self, **kwargs: Any) -> dict[str, Any]:
        self._fail("get_item", kwargs)
        item = self.items.get(str(kwargs["Key"][self.key]))
        return {"Item": copy.deepcopy(item)} if item is not None else {}

    def delete_item(self, **kwargs: Any) -> dict[str, Any]:
        self._fail("delete_item", kwargs)
        old = self.items.pop(str(kwargs["Key"][self.key]), None)
        if old is not None and kwargs.get("ReturnValues") == "ALL_OLD":
            return {"Attributes": old}
        return {}

    def update_item(self, **kwargs: Any) -> dict[str, Any]:
        self._fail("update_item", kwargs)
        expression = kwargs["UpdateExpression"]
        one_attribute = {
            "ADD #ids :one": self._set_update,
            "DELETE #ids :one": self._set_update,
            "SET #a = :v": self._put_attribute,
            "SET #a = :v, expires_at = :exp": self._put_expiring,  # F40-T3: set_entry
            "REMOVE #a": self._remove_attribute,  # F40-T3: drop_entry
        }
        if expression in one_attribute:
            return one_attribute[expression](expression.split()[0], kwargs)
        if expression == "SET revoked = :yes, renewed = :at":  # F05-T27: renew_token, guarded
            assert kwargs["ConditionExpression"] == (
                "attribute_exists(#k) AND (attribute_not_exists(revoked) OR revoked = :no)"
            )
            item = self.items.get(str(kwargs["Key"][self.key]))
            values = kwargs["ExpressionAttributeValues"]
            if item is None or item.get("revoked", False) != values[":no"]:
                raise client_error("ConditionalCheckFailedException", "UpdateItem")
            item["revoked"] = values[":yes"]
            item["renewed"] = values[":at"]
            return {}
        if expression == "SET last_used = :at":  # F05-T29: touch_token, at most once a day
            assert kwargs["ConditionExpression"] == (
                "attribute_exists(#k) AND (attribute_not_exists(last_used) OR last_used <= :before)"
            )
            item = self.items.get(str(kwargs["Key"][self.key]))
            values = kwargs["ExpressionAttributeValues"]
            if item is None or str(item.get("last_used", "")) > values[":before"]:
                raise client_error("ConditionalCheckFailedException", "UpdateItem")
            item["last_used"] = values[":at"]
            return {}
        if expression == "SET dco_version = :v":  # F25-R16: set_dco_version, identities only
            assert kwargs["ConditionExpression"] == "attribute_exists(pseudonym)"
            item = self.items.get(str(kwargs["Key"][self.key]))
            if item is None or "pseudonym" not in item:
                raise client_error("ConditionalCheckFailedException", "UpdateItem")
            value = kwargs["ExpressionAttributeValues"][":v"]
            if value is None:
                item.pop("dco_version", None)  # a NULL reads back as absent
            else:
                item["dco_version"] = value
            return {}
        if expression == "SET revoked = :yes":  # F05-T21: revoke_tokens marks an existing row
            item = self.items[str(kwargs["Key"][self.key])]
            item["revoked"] = kwargs["ExpressionAttributeValues"][":yes"]
            return {}
        # The counter expression (bump_counter); anything else is a test error.
        assert expression == ("ADD #c :n SET expires_at = if_not_exists(expires_at, :exp)")
        counter = kwargs["ExpressionAttributeNames"]["#c"]
        values = through_dynamo(kwargs["ExpressionAttributeValues"])
        key = str(kwargs["Key"][self.key])
        item = self.items.setdefault(key, {self.key: key})
        item[counter] = Decimal(item.get(counter, 0)) + values[":n"]
        item.setdefault("expires_at", values[":exp"])
        assert kwargs["ReturnValues"] == "UPDATED_NEW"
        return {"Attributes": {counter: item[counter]}}

    def _put_attribute(self, action: str, kwargs: dict[str, Any]) -> dict[str, Any]:
        """A page of viewers' questions or an answer's verdicts (F39-T3): ``SET`` of one named
        attribute, as DynamoDB does it — an absent item is created, and the value comes back
        as boto3 hands it back."""
        assert action == "SET"
        name = kwargs["ExpressionAttributeNames"]["#a"]
        key = str(kwargs["Key"][self.key])
        item = self.items.setdefault(key, {self.key: key})
        item[name] = through_dynamo(kwargs["ExpressionAttributeValues"])[":v"]
        return {}

    def _put_expiring(self, action: str, kwargs: dict[str, Any]) -> dict[str, Any]:
        """A named entry with a lifetime (F40-T3): the attribute, and the item's ``expires_at``
        moved to the time given."""
        self._put_attribute(action, kwargs)
        item = self.items[str(kwargs["Key"][self.key])]
        item["expires_at"] = through_dynamo(kwargs["ExpressionAttributeValues"])[":exp"]
        return {}

    def _remove_attribute(self, action: str, kwargs: dict[str, Any]) -> dict[str, Any]:
        """``REMOVE`` of one named attribute (F40-T3), as DynamoDB does it: an absent item or
        an absent name is no error."""
        assert action == "REMOVE"
        item = self.items.get(str(kwargs["Key"][self.key]))
        if item is not None:
            item.pop(kwargs["ExpressionAttributeNames"]["#a"], None)
        return {}

    def _set_update(self, action: str, kwargs: dict[str, Any]) -> dict[str, Any]:
        """The submissions index (F07-T16): ``ADD``/``DELETE`` on a string set, as DynamoDB does
        it — an absent attribute is created by ``ADD``, and a set emptied by ``DELETE`` is
        removed, because DynamoDB cannot store an empty set."""
        attribute = kwargs["ExpressionAttributeNames"]["#ids"]
        values = through_dynamo(kwargs["ExpressionAttributeValues"])[":one"]
        assert isinstance(values, set) and all(isinstance(v, str) for v in values), values
        key = str(kwargs["Key"][self.key])
        item = self.items.setdefault(key, {self.key: key})
        current = set(item.get(attribute) or set())
        current = current | values if action == "ADD" else current - values
        if current:
            item[attribute] = current
        else:
            item.pop(attribute, None)
        return {}

    def scan(self, **kwargs: Any) -> dict[str, Any]:
        """Paged as DynamoDB pages: a filter applies to each page after it is read, so a page may
        come back with fewer items, or none, and still carry ``LastEvaluatedKey``."""
        self._fail("scan", kwargs)
        keys = list(self.items)
        after = kwargs.get("ExclusiveStartKey")
        start = keys.index(after[self.key]) + 1 if after else 0
        page = keys[start : start + self.page_size]
        items = [copy.deepcopy(self.items[k]) for k in page]
        if "FilterExpression" in kwargs:  # the one filter the seam writes (revoke_tokens)
            assert kwargs["FilterExpression"] == "begins_with(#k, :prefix) AND identity_id = :id"
            name = kwargs["ExpressionAttributeNames"]["#k"]
            values = kwargs["ExpressionAttributeValues"]
            items = [
                i
                for i in items
                if str(i.get(name, "")).startswith(values[":prefix"])
                and i.get("identity_id") == values[":id"]
            ]
        out: dict[str, Any] = {"Items": items}
        if start + self.page_size < len(keys):
            out["LastEvaluatedKey"] = {self.key: page[-1]}
        return out


@dataclass
class FakeClient:
    tables: dict[str, FakeTable]
    missing: set[str] = field(default_factory=set)  # never provisioned (R13)
    unreachable: set[str] = field(default_factory=set)
    transact_failure: Exception | None = None
    transactions: list[list[dict[str, Any]]] = field(default_factory=list)
    exceptions: Any = field(
        default_factory=lambda: SimpleNamespace(
            TransactionCanceledException=TransactionCanceledException
        )
    )

    def describe_table(self, **kwargs: Any) -> dict[str, Any]:
        name = kwargs["TableName"]
        if name in self.missing:
            raise client_error("ResourceNotFoundException", "DescribeTable", "Requested resource")
        if name in self.unreachable:
            msg = "Could not connect to the endpoint URL"
            raise ConnectionError(msg)  # botocore's EndpointConnectionError is not a ClientError
        return {"Table": {"TableName": name, "TableStatus": "ACTIVE"}}

    def transact_write_items(self, **kwargs: Any) -> dict[str, Any]:
        items = kwargs["TransactItems"]
        self.transactions.append(copy.deepcopy(items))
        if self.transact_failure is not None:
            raise self.transact_failure
        reasons: list[dict[str, str]] = []
        for entry in items:
            put = entry["Put"]
            table = self.tables[put["TableName"]]
            key = str(put["Item"][table.key])
            condition = put.get("ConditionExpression")
            assert condition in (None, f"attribute_not_exists({table.key})")
            if condition and key in table.items:
                reasons.append(
                    {"Code": "ConditionalCheckFailed", "Message": "The conditional request failed"}
                )
            else:
                reasons.append({"Code": "None"})
        if any(r["Code"] != "None" for r in reasons):
            raise cancelled(reasons)
        for entry in items:
            put = entry["Put"]
            self.tables[put["TableName"]].put_item(Item=put["Item"])
        return {}


@dataclass
class FakeResource:
    client: FakeClient

    @property
    def meta(self) -> Any:
        return SimpleNamespace(client=self.client)

    def Table(self, name: str) -> FakeTable:  # noqa: N802 — boto3's own spelling
        """Lazy, like boto3's: a handle to a table nobody has checked exists."""
        return self.client.tables[name]


def fake_resource(**overrides: Any) -> FakeResource:
    tables = {
        TABLES["identities"]: FakeTable(TABLES["identities"], "id"),
        TABLES["tokens"]: FakeTable(TABLES["tokens"], "key"),
        TABLES["claims"]: FakeTable(TABLES["claims"], "id"),
    }
    return FakeResource(FakeClient(tables, **overrides))


def dynamo(resource: FakeResource | None = None) -> DynamoStore:
    return DynamoStore(**TABLES, resource=resource or fake_resource())


@pytest.fixture(params=["memory", "dynamodb"])
def both(request: pytest.FixtureRequest) -> Store:
    """The route tests' fake and the production store, one behaviour at a time."""
    if request.param == "memory":
        return MemoryStore()
    return dynamo()


def identity(pseudonym: str = "Alice", reference: str = "alice", id_: str = "01H") -> Identity:
    return Identity(id_, pseudonym, "github", reference, "2026-09-10T12:00:00Z")


def claim(id_: str, released: str | None = None) -> Claim:
    return Claim(id_, "node", "target", "01H", "2026-09-10T12:00:00Z", "2026-09-11", released)


# --- check (R13) -------------------------------------------------------------------------------


def test_check_names_the_missing_table_by_role_and_name() -> None:
    resource = fake_resource(missing={TABLES["tokens"]})
    assert DynamoStore(**TABLES, resource=resource).check() == ["tokens table 'opn-tokens'"]


def test_check_names_every_missing_table_in_role_order() -> None:
    resource = fake_resource(missing=set(TABLES.values()))
    assert DynamoStore(**TABLES, resource=resource).check() == [
        "identities table 'opn-identities'",
        "tokens table 'opn-tokens'",
        "claims table 'opn-claims'",
    ]


def test_check_reports_an_unreachable_endpoint_as_missing() -> None:
    """An outage is not a ClientError; the health check must still name the table (C7)."""
    resource = fake_resource(unreachable={TABLES["claims"]})
    assert DynamoStore(**TABLES, resource=resource).check() == ["claims table 'opn-claims'"]


def test_check_healthy_is_empty_for_both_stores(both: Store) -> None:
    assert both.check() == []


# --- put_identity: the uniqueness transaction (R4, R6) -----------------------------------------


def test_identity_transaction_writes_the_row_and_two_conditional_markers() -> None:
    resource = fake_resource()
    dynamo(resource).put_identity(identity("Alice", "alice"))
    (items,) = resource.client.transactions
    assert [i["Put"]["TableName"] for i in items] == [TABLES["identities"]] * 3
    assert "ConditionExpression" not in items[0]["Put"]
    assert items[0]["Put"]["Item"]["id"] == "01H"
    assert items[1]["Put"] == {
        "TableName": TABLES["identities"],
        "Item": {"id": KEY_PSEUDONYM + "alice", "what": "pseudonym", "identity_id": "01H"},
        "ConditionExpression": "attribute_not_exists(id)",
    }
    assert items[2]["Put"]["Item"]["id"] == KEY_PROOF_REF + "github#alice"
    assert items[2]["Put"]["ConditionExpression"] == "attribute_not_exists(id)"


def test_pseudonym_conflict_is_case_insensitive_in_both_stores(both: Store) -> None:
    both.put_identity(identity("Alice", "alice", "01H"))
    with pytest.raises(ConflictError) as raised:
        both.put_identity(identity("ALICE", "someone-else", "01J"))
    assert raised.value.what == "pseudonym"
    assert both.get_identity("01J") is None


def test_proof_reference_conflict_names_the_rule_in_both_stores(both: Store) -> None:
    both.put_identity(identity("Alice", "alice", "01H"))
    with pytest.raises(ConflictError) as raised:
        both.put_identity(identity("Alice2", "alice", "01J"))
    assert raised.value.what == "proof-reference"
    assert both.get_identity("01J") is None
    assert both.count_identities_by_proof("github", "alice") == 1


def test_both_rules_violated_names_the_pseudonym_first_in_both_stores(both: Store) -> None:
    both.put_identity(identity("Alice", "alice", "01H"))
    with pytest.raises(ConflictError) as raised:
        both.put_identity(identity("alice", "alice", "01J"))
    assert raised.value.what == "pseudonym"


def test_conflict_on_the_identity_row_itself_is_not_a_uniqueness_conflict() -> None:
    """Index 0 is the identity row; a failure there is not one of the two rules, so it is
    re-raised as the transaction error rather than misreported as a pseudonym clash."""
    resource = fake_resource(
        transact_failure=cancelled(
            [{"Code": "ConditionalCheckFailed"}, {"Code": "None"}, {"Code": "None"}]
        )
    )
    with pytest.raises(TransactionCanceledException):
        dynamo(resource).put_identity(identity())


@pytest.mark.parametrize(
    "reasons",
    [
        [{"Code": "None"}, {"Code": "TransactionConflict"}, {"Code": "None"}],
        [{"Code": "None"}, {"Code": "ProvisionedThroughputExceeded"}, {"Code": "None"}],
        [
            {"Code": "None"},
            {"Code": "ValidationError", "Message": "item too large"},
            {"Code": "None"},
        ],
        [],
    ],
    ids=["transaction-conflict", "throughput", "validation", "no-reasons"],
)
def test_cancellation_for_another_reason_is_re_raised_not_swallowed(
    reasons: list[dict[str, str]],
) -> None:
    resource = fake_resource(transact_failure=cancelled(reasons))
    with pytest.raises(TransactionCanceledException) as raised:
        dynamo(resource).put_identity(identity())
    assert not isinstance(raised.value, ConflictError)
    assert raised.value.response.get("CancellationReasons") == reasons


def test_a_client_error_that_is_not_a_cancellation_propagates() -> None:
    failure = client_error("ProvisionedThroughputExceededException", "TransactWriteItems")
    resource = fake_resource(transact_failure=failure)
    with pytest.raises(ClientError) as raised:
        dynamo(resource).put_identity(identity())
    assert raised.value is failure


# --- reads (R4) --------------------------------------------------------------------------------


def test_get_identity_absent_is_none_in_both_stores(both: Store) -> None:
    assert both.get_identity("nobody") is None


def test_get_identity_of_a_marker_row_is_none() -> None:
    """The uniqueness markers share the table; asking for one by id must not yield an identity
    made of the marker's fields."""
    store = dynamo()
    store.put_identity(identity("Alice", "alice"))
    assert store.get_identity(KEY_PSEUDONYM + "alice") is None
    assert store.get_identity(KEY_PROOF_REF + "github#alice") is None
    assert store.get_identity("01H") == identity("Alice", "alice")


def test_count_identities_by_proof_in_both_stores(both: Store) -> None:
    assert both.count_identities_by_proof("github", "alice") == 0
    both.put_identity(identity("Alice", "alice"))
    assert both.count_identities_by_proof("github", "alice") == 1
    assert both.count_identities_by_proof("tutorial", "alice") == 0


def test_get_token_absent_is_none_in_both_stores(both: Store) -> None:
    assert both.get_token("deadbeef") is None


def test_token_row_carries_the_hash_only_under_the_token_prefix() -> None:
    resource = fake_resource()
    store = dynamo(resource)
    store.put_token(TokenRecord("hash-1", "01H", "2026-09-10T12:00:00Z"))
    item = resource.client.tables[TABLES["tokens"]].items[KEY_TOKEN + "hash-1"]
    assert item == {
        "key": KEY_TOKEN + "hash-1",
        "token_hash": "hash-1",
        "identity_id": "01H",
        "created": "2026-09-10T12:00:00Z",
        "revoked": False,
    }
    assert store.get_token("hash-1") == TokenRecord("hash-1", "01H", "2026-09-10T12:00:00Z")


def test_revoked_token_round_trips_in_both_stores(both: Store) -> None:
    both.put_token(TokenRecord("hash-1", "01H", "2026-09-10T12:00:00Z", revoked=True))
    found = both.get_token("hash-1")
    assert found is not None
    assert found.revoked is True


def test_token_row_without_the_revoked_field_reads_as_live() -> None:
    resource = fake_resource()
    resource.client.tables[TABLES["tokens"]].put_item(
        Item={
            "key": KEY_TOKEN + "old",
            "token_hash": "old",
            "identity_id": "01H",
            "created": "2026-09-10T12:00:00Z",
        }
    )
    found = dynamo(resource).get_token("old")
    assert found is not None
    assert found.revoked is False


# --- jobs (F06-R3): the Decimal round trip ---------------------------------------------------


JOB = {
    "id": "job-1",
    "attempt": 1,
    "steps": [{"step": 1, "ms": 1200}, {"step": 2, "ms": 0}],
    "nested": {"depth": {"n": 3}},
    "label": "x",
    "flag": True,
    "none": None,
}


def test_job_record_reads_back_with_plain_ints_not_decimals_in_both_stores(both: Store) -> None:
    """The live-found defect: a DynamoDB Decimal reaching ``json.dumps`` in a pull-request
    body. The store converts on read, so the seam's contract holds on both sides."""
    both.put_job("job-1", JOB, LATER)
    found = both.get_job("job-1")
    assert found == JOB
    assert found is not None
    assert type(found["attempt"]) is int
    assert type(found["steps"][0]["ms"]) is int
    assert type(found["nested"]["depth"]["n"]) is int
    assert found["flag"] is True


def test_job_item_stores_dynamo_decimals_and_a_ttl_epoch() -> None:
    resource = fake_resource()
    dynamo(resource).put_job("job-1", JOB, LATER)
    item = resource.client.tables[TABLES["tokens"]].items[KEY_JOB + "job-1"]
    assert item["expires_at"] == Decimal(int(LATER.timestamp()))
    assert isinstance(item["job"]["attempt"], Decimal)


def test_get_job_absent_is_none_in_both_stores(both: Store) -> None:
    assert both.get_job("nothing") is None


def test_get_job_returns_a_copy_in_both_stores(both: Store) -> None:
    both.put_job("job-1", JOB, LATER)
    first = both.get_job("job-1")
    assert first is not None
    first["attempt"] = 99
    second = both.get_job("job-1")
    assert second is not None
    assert second["attempt"] == 1


def test_job_item_whose_record_is_not_an_object_is_none() -> None:
    resource = fake_resource()
    resource.client.tables[TABLES["tokens"]].put_item(
        Item={"key": KEY_JOB + "job-1", "job": "corrupt", "expires_at": 1}
    )
    assert dynamo(resource).get_job("job-1") is None


def test_a_float_in_a_job_record_is_stored_by_dynamodb_like_memory(both: Store) -> None:
    """Seam parity (C7): boto3 refuses a float outright, so `storable` sends a Decimal and `plain`
    reads it back as the float that was written. Both stores must agree, so both are driven."""
    both.put_job("job-1", {"ratio": 0.5}, LATER)
    assert both.get_job("job-1") == {"ratio": 0.5}


def test_floats_survive_nesting_and_keep_their_value_in_both_stores(both: Store) -> None:
    """The conversion is recursive, and goes through `str` so the number that comes back is the
    number that was written rather than a binary expansion of it."""
    record = {"outer": {"ratio": 0.1}, "list": [1.5, 2, True], "whole": 3.0}
    both.put_job("job-2", record, LATER)
    read = both.get_job("job-2")
    assert read is not None
    assert read["outer"]["ratio"] == 0.1
    assert read["list"][0] == 1.5
    assert read["list"][2] is True  # a bool is not a number to be converted
    assert read["whole"] == 3  # integral values come back as int, as `plain` documents


def test_a_non_finite_float_is_refused_by_name() -> None:
    """NaN and the infinities have no DynamoDB representation and are not valid JSON either, so
    they are refused here rather than reaching boto3 as a puzzle."""
    for bad in (float("nan"), float("inf"), float("-inf")):
        with pytest.raises(ValueError, match="non-finite"):
            storemod.storable({"x": bad})


def test_an_ephemeral_record_carrying_a_float_round_trips_in_both_stores(both: Store) -> None:
    """The other free-form write takes the same conversion; a nonce payload is caller data too."""
    both.put_ephemeral("nonce-1", {"ratio": 0.25}, LATER)
    assert both.take_ephemeral("nonce-1", NOW) == {"ratio": 0.25}


def test_plain_converts_decimals_by_integrality() -> None:
    assert storemod.plain(Decimal("2")) == 2
    assert type(storemod.plain(Decimal("2"))) is int
    assert storemod.plain(Decimal("2.5")) == 2.5
    assert storemod.plain({"a": [Decimal("1"), (Decimal("0.25"),)], "s": {Decimal("3")}}) == {
        "a": [1, [0.25]],
        "s": {3},
    }


# --- claims (F05-R7) ---------------------------------------------------------------------------


def test_get_claim_absent_is_none_in_both_stores(both: Store) -> None:
    assert both.get_claim("nothing") is None


def test_claim_round_trips_with_and_without_release_in_both_stores(both: Store) -> None:
    both.put_claim(claim("c1"))
    both.put_claim(claim("c2", "2026-09-10T13:00:00Z"))
    assert both.get_claim("c1") == claim("c1")
    assert both.get_claim("c2") == claim("c2", "2026-09-10T13:00:00Z")


def test_claim_row_with_an_empty_released_string_reads_as_unreleased() -> None:
    resource = fake_resource()
    resource.client.tables[TABLES["claims"]].put_item(Item={**asdict(claim("c1")), "released": ""})
    assert dynamo(resource).get_claim("c1") == claim("c1")


def test_list_claims_pages_through_last_evaluated_key_and_sorts_by_id() -> None:
    resource = fake_resource()
    store = dynamo(resource)
    for id_ in ("c3", "c1", "c5", "c2", "c4"):
        store.put_claim(claim(id_))
    assert [c.id for c in store.list_claims()] == ["c1", "c2", "c3", "c4", "c5"]
    scans = [k for op, k in resource.client.tables[TABLES["claims"]].calls if op == "scan"]
    assert len(scans) == 3
    assert scans[0] == {}
    assert [s["ExclusiveStartKey"]["id"] for s in scans[1:]] == ["c1", "c2"]


def test_list_claims_empty_in_both_stores(both: Store) -> None:
    assert both.list_claims() == []


def test_list_claims_sorted_by_id_in_both_stores(both: Store) -> None:
    for id_ in ("b", "a", "c"):
        both.put_claim(claim(id_))
    assert [c.id for c in both.list_claims()] == ["a", "b", "c"]


# --- ephemeral items (R3 state nonces, F06-R7 nonces; C7) ---------------------------------------


def test_take_ephemeral_is_single_use_in_both_stores(both: Store) -> None:
    both.put_ephemeral("state#n1", {"redirect": "/x"}, LATER)
    assert both.take_ephemeral("state#n1", NOW) == {"redirect": "/x"}
    assert both.take_ephemeral("state#n1", NOW) is None


def test_take_ephemeral_absent_is_none_in_both_stores(both: Store) -> None:
    assert both.take_ephemeral("state#none", NOW) is None


@pytest.mark.parametrize("late_by", [timedelta(0), timedelta(seconds=1), timedelta(days=1)])
def test_expired_ephemeral_is_none_and_consumed_in_both_stores(
    both: Store, late_by: timedelta
) -> None:
    """At or after expiry the item is gone: DynamoDB's TTL sweep lags by up to 48 hours, so
    the store must not trust the row's presence."""
    both.put_ephemeral("state#n1", {"x": 1}, LATER)
    assert both.take_ephemeral("state#n1", LATER + late_by) is None
    assert both.take_ephemeral("state#n1", NOW) is None


def test_ephemeral_item_carries_the_ttl_attribute_as_an_epoch() -> None:
    resource = fake_resource()
    dynamo(resource).put_ephemeral("state#n1", {"x": 1}, LATER)
    item = resource.client.tables[TABLES["tokens"]].items["state#n1"]
    assert item["expires_at"] == Decimal(int(LATER.timestamp()))
    assert item["data"] == {"x": Decimal(1)}


def test_take_ephemeral_returns_plain_ints_like_memory(both: Store) -> None:
    both.put_ephemeral("proof#n1", {"job": "j", "attempt": 2}, LATER)
    taken = both.take_ephemeral("proof#n1", NOW)
    assert taken == {"job": "j", "attempt": 2}
    assert taken is not None
    assert isinstance(taken["attempt"], int | Decimal)


def test_take_ephemeral_returns_exact_ints_on_dynamodb() -> None:
    """Seam parity (F05-T6): what went in comes back out, an ``int`` and not a ``Decimal``,
    as ``get_job`` already guaranteed."""
    store = dynamo()
    store.put_ephemeral("proof#n1", {"attempt": 2}, LATER)
    taken = store.take_ephemeral("proof#n1", NOW)
    assert taken is not None
    assert type(taken["attempt"]) is int


def test_take_ephemeral_deletes_with_return_all_old_in_one_call() -> None:
    """Read-and-delete in one step (single use): a race between two callbacks with the same
    state cannot both win."""
    resource = fake_resource()
    store = dynamo(resource)
    store.put_ephemeral("state#n1", {"x": "y"}, LATER)
    store.take_ephemeral("state#n1", NOW)
    ops = [op for op, _ in resource.client.tables[TABLES["tokens"]].calls]
    assert ops == ["put_item", "delete_item"]
    (delete,) = [
        k for op, k in resource.client.tables[TABLES["tokens"]].calls if op == "delete_item"
    ]
    assert delete == {"Key": {"key": "state#n1"}, "ReturnValues": "ALL_OLD"}


def test_ephemeral_data_that_is_not_an_object_is_none() -> None:
    resource = fake_resource()
    resource.client.tables[TABLES["tokens"]].put_item(
        Item={"key": "state#n1", "data": "corrupt", "expires_at": int(LATER.timestamp())}
    )
    assert dynamo(resource).take_ephemeral("state#n1", NOW) is None


def test_ephemeral_row_without_a_ttl_reads_as_expired() -> None:
    resource = fake_resource()
    resource.client.tables[TABLES["tokens"]].put_item(Item={"key": "state#n1", "data": {"x": 1}})
    assert dynamo(resource).take_ephemeral("state#n1", NOW) is None


def test_take_ephemeral_propagates_a_store_outage() -> None:
    """A throttled or unreachable table is an outage, not an expired nonce (C7; F05-T6): the
    error propagates so the app's boundary answers as it does for every other store failure,
    rather than the caller answering 400 state-invalid. An absent item is never an error on an
    unconditional DeleteItem — it is a response with no Attributes — so nothing is caught."""
    resource = fake_resource()
    resource.client.tables[TABLES["tokens"]].failure = client_error(
        "ProvisionedThroughputExceededException", "DeleteItem"
    )
    with pytest.raises(ClientError, match="ProvisionedThroughputExceededException"):
        dynamo(resource).take_ephemeral("state#n1", NOW)


def test_take_ephemeral_does_not_swallow_a_programming_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    resource = fake_resource()

    def broken(**kwargs: Any) -> dict[str, Any]:
        msg = "delete_item() got an unexpected keyword"
        raise TypeError(msg)

    monkeypatch.setattr(resource.client.tables[TABLES["tokens"]], "delete_item", broken)
    with pytest.raises(TypeError):
        dynamo(resource).take_ephemeral("state#n1", NOW)


# --- counters (R6, F06-R2) ---------------------------------------------------------------------


def test_bump_counter_counts_from_one_in_both_stores(both: Store) -> None:
    assert [both.bump_counter("rate#w#s#0", LATER) for _ in range(3)] == [1, 2, 3]
    assert both.bump_counter("rate#w#other#0", LATER) == 1


def test_bump_counter_returns_an_int_not_a_decimal() -> None:
    count = dynamo().bump_counter("rate#w#s#0", LATER)
    assert type(count) is int


def test_bump_counter_sets_the_ttl_once_and_adds_atomically() -> None:
    resource = fake_resource()
    store = dynamo(resource)
    store.bump_counter("rate#w#s#0", LATER)
    store.bump_counter("rate#w#s#0", LATER + timedelta(hours=1))
    item = resource.client.tables[TABLES["tokens"]].items["rate#w#s#0"]
    assert item["count"] == Decimal(2)
    assert item["expires_at"] == Decimal(int(LATER.timestamp()))
    calls = resource.client.tables[TABLES["tokens"]].calls
    assert all(op == "update_item" for op, _ in calls)
    assert calls[0][1]["ExpressionAttributeValues"] == {":n": 1, ":exp": int(LATER.timestamp())}


def test_bump_counter_adds_by_any_amount_in_both_stores(both: Store) -> None:
    """F13-T28: a reservation takes several at once and gives back what it did not use."""
    assert both.bump_counter("rate#check#s#0", LATER, by=3) == 3
    assert both.bump_counter("rate#check#s#0", LATER, by=-2) == 1
    assert both.bump_counter("rate#check#s#0", LATER) == 2


def test_bump_counter_failure_propagates() -> None:
    """A rate limit that cannot be counted is not a rate limit that passed (C7)."""
    resource = fake_resource()
    resource.client.tables[TABLES["tokens"]].failure = client_error(
        "ProvisionedThroughputExceededException", "UpdateItem"
    )
    with pytest.raises(ClientError):
        dynamo(resource).bump_counter("rate#w#s#0", LATER)


# --- build (C6) --------------------------------------------------------------------------------


def test_build_dynamodb_names_the_three_tables_from_settings(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import boto3  # noqa: PLC0415 — patched at the seam's own import

    resource = fake_resource()
    asked: list[str] = []

    def fake_boto_resource(service: str) -> FakeResource:
        asked.append(service)
        return resource

    monkeypatch.setattr(boto3, "resource", fake_boto_resource)
    settings = SimpleNamespace(store="dynamodb", **{f"table_{k}": v for k, v in TABLES.items()})
    built = storemod.build(settings)
    assert isinstance(built, DynamoStore)
    assert asked == ["dynamodb"]
    assert built.check() == []


def test_build_memory_ignores_table_names() -> None:
    settings = SimpleNamespace(store="memory", table_identities=None)
    assert isinstance(storemod.build(settings), MemoryStore)


def test_release_renders_the_time(both: Store) -> None:
    released = storemod.release(claim("c1"), NOW)
    both.put_claim(released)
    found = both.get_claim("c1")
    assert found is not None
    assert found.released == "2026-09-10T12:00:00Z"


def check_log(id_: str, **overrides: Any) -> CheckLog:
    fields: dict[str, Any] = {
        "id": id_,
        "created": "2026-09-14T10:00:00Z",
        "caller_kind": "address",
        "caller": "ab" * 32,
        "target_id": "erdos-376",
        "node_id": None,
        "mode": "check",
        "environment": "lean-4.33.0",
        "content_sha256": "cd" * 32,
        "content_bytes": 1234,
        "outcome": "answered",
        "okay": False,
        "error_count": 2,
        "lint": ["helper-declarations", "sorry-present"],
        "axle_request_id": "8d2d5549",
        "upstream_status": None,
        "latency_ms": 812,
    }
    return CheckLog(**{**fields, **overrides})


def test_check_log_round_trips(both: Store) -> None:
    """F13-AC8: a check record comes back exactly from both stores — its nulls, its booleans and
    its integers (DynamoDB returns Decimals) — and an absent id is None."""
    answered = check_log("01CHECK1")
    refused = check_log(
        "01CHECK2",
        caller_kind="identity",
        caller="01IDENTITY",
        node_id="erdos-376",
        mode="verify",
        outcome="upstream-unavailable",
        okay=None,
        error_count=None,
        lint=[],
        axle_request_id=None,
        upstream_status=503,
    )
    for record in (answered, refused):
        both.put_check(record)
        assert both.get_check(record.id) == record
    assert both.get_check("01MISSING") is None


def test_check_log_item_carries_no_content() -> None:
    """F13-R9, C9 v2: the stored item has the hash and the size and no field holding the text."""
    resource = fake_resource()
    dynamo(resource).put_check(check_log("01CHECK3"))
    item = resource.meta.client.tables[TABLES["tokens"]].items[KEY_CHECK + "01CHECK3"]
    assert set(item) == {"key", "check"}
    assert "content" not in item["check"] and item["check"]["content_bytes"] == 1234


def test_revoke_tokens_reaches_every_page_in_both_stores(both: Store) -> None:
    """F05-T21: an identity's tokens are found by a scan of the ``token#`` rows on DynamoDB,
    across pages (the fake's are two items) and past every other key prefix in the table."""
    both.put_identity(identity())
    both.put_identity(identity("Bob", "bob", "02B"))
    for n in range(3):
        both.put_token(TokenRecord(f"a{n}", "01H", "2026-09-10T12:00:00Z"))
        both.bump_counter(f"rate#write#01H#{n}", LATER)  # another prefix, same identity text
    both.put_token(TokenRecord("b0", "02B", "2026-09-10T12:00:00Z"))
    assert both.revoke_tokens("01H") == 3
    assert [both.get_token(f"a{n}").revoked for n in range(3)] == [True] * 3  # type: ignore[union-attr]
    assert both.get_token("b0").revoked is False  # type: ignore[union-attr]
    assert both.revoke_tokens("01H") == 0


def test_an_identity_is_found_by_its_pseudonym_in_both_stores(both: Store) -> None:
    both.put_identity(identity())
    found = both.get_identity_by_pseudonym("ALICE")
    assert found is not None and found.id == "01H"
    assert both.get_identity_by_pseudonym("nobody") is None


# --- F23-T3: a web session is read without being spent, and dropped by its holder ---------------


def test_get_ephemeral_reads_without_spending_and_drop_deletes_in_both_stores(both: Store) -> None:
    now = datetime(2026, 10, 7, 12, 0, tzinfo=UTC)
    later = now + timedelta(hours=8)
    both.put_ephemeral("websession#x", {"identity_id": "01H", "expires": "e"}, later)
    assert both.get_ephemeral("websession#x", now) == {"identity_id": "01H", "expires": "e"}
    assert both.get_ephemeral("websession#x", now) is not None  # still there
    assert both.get_ephemeral("websession#x", later) is None  # expired
    assert both.get_ephemeral("websession#absent", now) is None
    both.drop_ephemeral("websession#x")
    both.drop_ephemeral("websession#x")  # dropping an absent key is not an error
    assert both.get_ephemeral("websession#x", now) is None


# --- review notices (F26-T11) ---------------------------------------------------------------------


def test_review_notices_are_a_set_union_per_target_in_both_stores(both: Store) -> None:
    """R15: what the App's notices have named, per target; a second add keeps the first's ids,
    another target is untouched, and an empty add writes nothing (DynamoDB cannot store an
    empty set, which the fake table refuses as DynamoDB does)."""
    assert both.review_notified("erdos-1") == set()
    both.add_review_notified("erdos-1", {"q-1", "q-2"})
    both.add_review_notified("erdos-1", {"q-2", "q-3"})
    both.add_review_notified("erdos-1", set())
    both.add_review_notified("erdos-2", set())
    assert both.review_notified("erdos-1") == {"q-1", "q-2", "q-3"}
    assert both.review_notified("erdos-2") == set()


def test_review_notices_are_one_string_set_under_their_prefix() -> None:
    resource = fake_resource()
    store = dynamo(resource)
    store.add_review_notified("erdos-1", {"q-1"})
    store.add_review_notified("erdos-2", set())
    items = resource.Table(TABLES["tokens"]).items
    assert items == {"reviewnotice#erdos-1": {"key": "reviewnotice#erdos-1", "ids": {"q-1"}}}
