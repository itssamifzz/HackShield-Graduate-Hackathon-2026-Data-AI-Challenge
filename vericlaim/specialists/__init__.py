"""Specialists: each takes a ClaimDossier and returns (evidences, attachment issues).

An issue is a dict {"ref", "error_state", "detail"}; the attachment then yields no evidence.
Specialists never decide anything.
"""
