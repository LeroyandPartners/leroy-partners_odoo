from . import models


def post_init_hook(env):
    _create_companies_followup_levels(env)


def _create_companies_followup_levels(env):
    """
    For each company, checks for the follow-up level with the highest delay and creates a new "Leroy & Partners"
    follow-up level with a delay of 15 days higher than the highest existing follow-up level (or 50 days).
    Then, set this new follow-up level as the default "Leroy & Partners" follow-up level for the company.
    """
    for company in env["res.company"].search([]):
        followup_level_highest_delay = env["account_followup.followup.line"].search(
            [("company_id", "=", company.id)], order="delay desc", limit=1
        )
        leroy_partners_followup_level = env["account_followup.followup.line"].create(
            {
                "name": "Leroy & Partners",
                "delay": followup_level_highest_delay.delay + 15
                if followup_level_highest_delay
                else 50,
                "company_id": company.id,
                "send_email": False,
                "is_leroy_partners": True,
                "auto_execute": True,
            }
        )
        company.leroy_followup_line_id = leroy_partners_followup_level


def uninstall_hook(env):
    """
    Removes all follow-up levels named "Leroy & Partners" for each company in the system.
    """
    for company in env["res.company"].search([]):
        # Remove the "Leroy & Partners" follow-up level for each company
        leroy_partners_followup_level = env["account_followup.followup.line"].search(
            [("company_id", "=", company.id), ("is_leroy_partners", "=", True)]
        )
        if leroy_partners_followup_level:
            leroy_partners_followup_level.unlink()
