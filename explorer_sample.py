"""Temporary stand-in for db.py and policy.py. Delete once both exist."""
import pandas as pd


def get_claims(filters=None):
    return pd.read_csv("data/expense_claims.csv")


def get_reviews():
    return pd.DataFrame(columns=["claim_id", "status", "comment", "reviewed_at"])


def evaluate_policy(df):
    return pd.DataFrame(columns=["claim_id", "flag", "reason"])
