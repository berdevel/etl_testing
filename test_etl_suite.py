# python -m unittest -v test_etl_suite.py

import unittest
import sqlite3

class TestETL(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.conn = sqlite3.connect("dwh.db")
        cls.cur = cls.conn.cursor()

    @classmethod
    def tearDownClass(cls):
        cls.conn.close()

    def test_completeness(self):

        self.cur.execute(
            "SELECT COUNT(*) FROM stg_sales"
        )
        stg_count = self.cur.fetchone()[0]

        self.cur.execute(
            "SELECT COUNT(*) FROM fact_sales"
        )
        fact_count = self.cur.fetchone()[0]

        self.cur.execute(
            """
            SELECT COUNT(*)
            FROM stg_sales
            WHERE status != 'APPROVED'
            """
        )
        rejected = self.cur.fetchone()[0]

        self.cur.execute(
            "SELECT COUNT(*) FROM etl_error_log"
        )
        errors = self.cur.fetchone()[0]

        self.cur.execute(
            """
            SELECT COUNT(*) - COUNT(DISTINCT tx_id)
            FROM stg_sales
            """
        )
        duplicates = self.cur.fetchone()[0]

        self.assertEqual(
            stg_count,
            fact_count + rejected + errors + duplicates
        )

    def test_fact_duplicates(self):

        self.cur.execute("""
        SELECT tx_id, COUNT(*)
        FROM fact_sales
        GROUP BY tx_id
        HAVING COUNT(*) > 1
        """)

        rows = self.cur.fetchall()

        self.assertEqual(len(rows), 0)

    def test_single_active_customer(self):

        self.cur.execute("""
        SELECT customer_id
        FROM dim_customer
        WHERE is_current = 1
        GROUP BY customer_id
        HAVING COUNT(*) > 1
        """)

        rows = self.cur.fetchall()

        self.assertEqual(len(rows), 0)

    def test_currency_conversion(self):

        self.cur.execute("""
        SELECT
            s.tx_id,
            f.amount_mxn,
            CASE
                WHEN s.currency='USD'
                THEN s.amount*20.0
                ELSE s.amount
            END expected_value
        FROM stg_sales s
        JOIN fact_sales f
        ON s.tx_id=f.tx_id
        """)

        mismatches = []

        for tx_id, actual, expected in self.cur.fetchall():

            if round(actual,2) != round(expected,2):
                mismatches.append(
                    f"{tx_id}: actual={actual}, expected={expected}"
                )

        self.assertEqual(
            len(mismatches),
            0,
            "\n".join(mismatches)
        )

    def test_orphan_records(self):

        self.cur.execute("""
        SELECT f.tx_id
        FROM fact_sales f
        LEFT JOIN dim_customer d
        ON f.customer_sk=d.customer_sk
        WHERE d.customer_sk IS NULL
        """)

        rows = self.cur.fetchall()

        self.assertEqual(len(rows),0)

    def test_scd_type2(self):

        self.cur.execute("""
        UPDATE dim_customer
        SET is_current=0,
            valid_to='2026-11-22'
        WHERE customer_id='C101'
        AND is_current=1
        """)

        self.cur.execute("""
        INSERT INTO dim_customer
        (
            customer_id,
            name,
            tier,
            city,
            is_current,
            valid_from,
            valid_to
        )
        VALUES
        (
            'C101',
            'Carlos Ruiz',
            'GOLD',
            'Zapopan',
            1,
            '2026-11-23',
            '9999-12-31'
        )
        """)

        self.conn.commit()

        self.cur.execute("""
        SELECT tier,is_current
        FROM dim_customer
        WHERE customer_id='C101'
        """)

        rows = self.cur.fetchall()

        self.assertEqual(len(rows),2)

        tiers = [r[0] for r in rows]

        self.assertIn("SILVER", tiers)
        self.assertIn("GOLD", tiers)