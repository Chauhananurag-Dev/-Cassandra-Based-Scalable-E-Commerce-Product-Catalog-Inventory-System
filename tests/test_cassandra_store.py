import os
import unittest
from unittest.mock import patch

from cassandra.auth import PlainTextAuthProvider

from cassandra_store import CassandraStoreError, get_session


class CassandraStoreTests(unittest.TestCase):
    def test_connects_to_direct_cassandra_contact_points(self) -> None:
        fake_session = object()
        environment = {
            "CASSANDRA_CONTACT_POINTS": " cassandra-a, cassandra-b, cassandra-a ",
            "CASSANDRA_PORT": "9142",
            "CASSANDRA_USERNAME": "catalog-admin",
            "CASSANDRA_PASSWORD": "private-password",
            "CASSANDRA_SSL": "false",
            "CASSANDRA_CA_CERT_PATH": "",
        }
        with patch.dict(os.environ, environment, clear=True), patch(
            "cassandra_store.KEYSPACE", "catalog_keyspace"
        ), patch("cassandra_store._cluster", None), patch(
            "cassandra_store._session", None
        ), patch("cassandra_store._signature", None), patch(
            "cassandra_store.Cluster"
        ) as cluster:
            cluster.return_value.connect.return_value = fake_session

            self.assertIs(get_session(), fake_session)

        cluster.assert_called_once()
        options = cluster.call_args.kwargs
        self.assertEqual(options["contact_points"], ["cassandra-a", "cassandra-b"])
        self.assertEqual(options["port"], 9142)
        self.assertIsInstance(options["auth_provider"], PlainTextAuthProvider)
        self.assertIsNone(options["ssl_context"])
        cluster.return_value.connect.assert_called_once_with("catalog_keyspace")

    def test_rejects_invalid_port_before_opening_connection(self) -> None:
        with patch.dict(
            os.environ,
            {"CASSANDRA_CONTACT_POINTS": "127.0.0.1", "CASSANDRA_PORT": "70000"},
            clear=True,
        ), patch("cassandra_store.KEYSPACE", "catalog_keyspace"), patch(
            "cassandra_store.Cluster"
        ) as cluster:
            with self.assertRaises(CassandraStoreError):
                get_session()
        cluster.assert_not_called()


if __name__ == "__main__":
    unittest.main()
