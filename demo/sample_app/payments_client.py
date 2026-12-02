"""Tiny checkout backend written against PaymentsAPI v1 (demo fixture)."""

import os

import requests

BASE_URL = "https://api.paymentsapi.example/v1"
API_KEY = os.environ.get("PAYMENTS_API_KEY", "test-key")


def _headers():
    return {"X-API-Key": API_KEY, "Content-Type": "application/json"}


def create_payment(amount_cents, currency, customer_id):
    body = {"amount": amount_cents, "currency": currency, "customer_id": customer_id}
    resp = requests.post(f"{BASE_URL}/payments", json=body, headers=_headers())
    resp.raise_for_status()
    return resp.json()


def get_payment(payment_id):
    resp = requests.get(f"{BASE_URL}/payments/{payment_id}", headers=_headers())
    resp.raise_for_status()
    return resp.json()


def list_payments(limit=20):
    resp = requests.get(f"{BASE_URL}/payments", params={"limit": limit}, headers=_headers())
    resp.raise_for_status()
    return resp.json()


def refund_payment(payment_id):
    resp = requests.post(f"{BASE_URL}/payments/{payment_id}/refund", headers=_headers())
    resp.raise_for_status()
    return resp.json()


def list_cards(customer_id):
    resp = requests.get(f"{BASE_URL}/customers/{customer_id}/cards", headers=_headers())
    resp.raise_for_status()
    return resp.json()


def describe(payment):
    cents = payment["amount"]
    line = f'{payment["id"]} for customer {payment["customer_id"]} at {payment["created_at"]}: {cents} cents'
    if payment.get("legacy_flag"):
        line += " (legacy)"
    return line
