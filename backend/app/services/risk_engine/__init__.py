"""Risk Engine: turns rain, soil, tide, drainage and canal data into a 0-100 score.

Rule-based (CLAUDE.md section 6, docs/RISK_METHOD.md). Pure functions: no database or
network access. Every weight and threshold comes from config/risk_weights.yaml.
"""
