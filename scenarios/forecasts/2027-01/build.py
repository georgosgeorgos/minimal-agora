"""Write the five January 2027 forecast scenarios. Facts are as of 2026-12-30."""

from pathlib import Path

import yaml

CASES = [
    {
        "question": "Who wins Nigeria's presidential election of 16 January 2027?",
        "description": (
            "Today is 30 December 2026. Nigeria elects a president on 16 January 2027; a winner "
            "needs the most votes and 25% in two thirds of states. There are 18 candidates, led by "
            "President Bola Tinubu (APC), Atiku Abubakar (ADC) and Peter Obi (NDC). On 23 December "
            "the Court of Appeal upheld the annulment of Atiku's ADC nomination; the ADC has gone to "
            "the Supreme Court and INEC says it will follow the final ruling. Polls disagree: one "
            "(November) modelled Tinubu 40, Obi 33, Atiku 23; an unweighted survey had Obi ahead at "
            "49. Voters complain of living costs and half rate the government poorly."
        ),
        "outcomes": ["tinubu_wins", "atiku_wins", "obi_wins", "other_or_no_result"],
        "state": {"campaign": {"atiku_on_ballot_uncertain": True}},
        "agents": {
            "governing_campaign": "The APC campaign defending the incumbent.",
            "adc_campaign": "The ADC campaign fighting both the election and the court case.",
            "ndc_campaign": "The NDC campaign seeking an upset.",
            "electorate_and_commission": "Voter blocs by region, and the electoral commission.",
        },
        "step": "2 days",
        "events": [
            (3, "court_ruling_due", "The Supreme Court must now rule on the ADC nomination."),
            (6, "campaigns_close", "Campaigning ends. Undecided voters make up their minds."),
            (8, "results_due", "Votes are counted and the commission must declare the result now."),
        ],
    },
    {
        "question": "What does the Bank of Japan decide on 22 January 2027?",
        "description": (
            "Today is 30 December 2026. On 18 December the Bank of Japan voted 7-2 to raise the "
            "call rate to about 1.5%, its third rise of 2026, and said it will keep raising as "
            "conditions allow. It sees moderate recovery with some weakness linked to the Middle "
            "East conflict, and a risk that underlying inflation overshoots 2%. It meets again "
            "21-22 January."
        ),
        "outcomes": ["hike", "hold", "cut"],
        "state": {"economy": {"policy_rate_pct": 1.5}},
        "agents": {
            "governor": "The governor, weighing consensus and timing.",
            "hawks": "Board members worried about inflation overshooting.",
            "doves": "Board members and government voices worried about weak demand.",
            "data_and_markets": "Incoming data, the yen and market expectations.",
        },
        "step": "3 days",
        "events": [
            (3, "data_released", "New inflation and wage figures are published."),
            (7, "meeting_day", "The policy meeting concludes. The board must announce now."),
        ],
    },
    {
        "question": "What does the US Federal Reserve decide on 27 January 2027?",
        "description": (
            "Today is 30 December 2026. On 9 December the FOMC voted 12-0 to raise the federal "
            "funds range to 4.00-4.25%, its second rise in a row, calling inflation elevated. The "
            "median projection for end-2027 is 4.6%. It meets again 26-27 January, after the "
            "jobs report (about 8 January) and inflation report (about 13 January)."
        ),
        "outcomes": ["hike", "hold", "cut"],
        "state": {"economy": {"policy_rate_upper_pct": 4.25}},
        "agents": {
            "chair": "The chair, building a majority.",
            "hawks": "Members worried that inflation stays high.",
            "doves": "Members worried about tightening too far.",
            "data_and_markets": "Incoming data and market expectations.",
        },
        "step": "3 days",
        "events": [
            (3, "jobs_report", "The December jobs report is published."),
            (5, "inflation_report", "The December inflation report is published."),
            (9, "meeting_day", "The FOMC meeting concludes. It must announce now."),
        ],
    },
    {
        "question": "What does the Bank of Canada decide on 27 January 2027?",
        "description": (
            "Today is 30 December 2026. On 9 December the Bank of Canada raised its overnight rate "
            "to 2.75%, the second rise in a row, saying the economy is resilient while inflation is "
            "too high and cost pressures elevated. It announces again on 27 January with a new "
            "Monetary Policy Report."
        ),
        "outcomes": ["hike", "hold", "cut"],
        "state": {"economy": {"policy_rate_pct": 2.75}},
        "agents": {
            "governor": "The governor, building consensus.",
            "hawks": "Council members worried about cost pressures.",
            "doves": "Council members worried about households and growth.",
            "data_and_markets": "Incoming data, trade news and market expectations.",
        },
        "step": "3 days",
        "events": [
            (5, "data_released", "New inflation and jobs figures are published."),
            (9, "meeting_day", "The decision is due. The council must announce now."),
        ],
    },
    {
        "question": "Who does Germany's Federal Convention elect as president on 30 January 2027?",
        "description": (
            "Today is 30 December 2026. The Federal Convention (1,260 members) meets on 30 January; "
            "631 votes are needed in the first two rounds, a plurality in the third. Ilse Aigner "
            "(CSU) was nominated by CDU/CSU and is backed by the SPD and Greens. Thomas Berthold "
            "was nominated by the AfD, Seda Basay-Yildiz stands for the Left and Harald Kujat for "
            "the BSW."
        ),
        "outcomes": ["aigner_elected", "other_elected"],
        "state": {"convention": {"members": 1260}},
        "agents": {
            "union": "CDU/CSU delegates.",
            "partners": "SPD and Green delegates.",
            "opposition": "AfD, Left and BSW delegates.",
            "secondary_delegates": "State delegates, free voters and possible dissenters.",
        },
        "step": "4 days",
        "events": [
            (4, "final_nominations", "Parties confirm their candidates and count support."),
            (7, "convention_votes", "The Convention votes now and must elect a president."),
        ],
    },
]


def build(index: int, case: dict) -> dict:
    steps = case["events"][-1][0] + 1
    flags = [o for o in case["outcomes"] if o != "other_or_no_result"]
    agents = [{"role": "actor", "name": n, "perspective": p} for n, p in case["agents"].items()]
    agents.append(
        {
            "role": "resolver",
            "name": "resolver",
            "perspective": (
                "Combines proposals realistically. Sets an outcome.* flag to true only when that "
                "event has actually happened in the story."
            ),
        }
    )
    return {
        "name": f"forecast-{index:02d}",
        "description": case["description"],
        "mode": "counterfactual",
        "n_trajectories": 2,
        "step_budget": steps,
        "review_interval": 1,
        "stepping": {"default_scale": case["step"]},
        "initial_state": {**case["state"], "outcome": {flag: False for flag in flags}},
        "agents": agents,
        "wildcards_enabled": True,
        "wildcards": [
            {"name": name, "at_step": step, "description": text}
            for step, name, text in case["events"]
        ],
        "termination": {
            "max_steps": steps,
            "conditions": [{"field": f"outcome.{f}", "equals": True} for f in flags],
        },
        "outcome": {
            "question": case["question"],
            "classifier": [
                {"name": f, "condition": {"field": f"outcome.{f}", "equals": True}} for f in flags
            ]
            + [
                {
                    "name": "undecided"
                    if len(flags) == len(case["outcomes"])
                    else case["outcomes"][-1],
                    "default": True,
                }
            ],
        },
    }


if __name__ == "__main__":
    here = Path(__file__).parent
    for i, case in enumerate(CASES, 1):
        path = here / f"forecast-{i:02d}.yaml"
        path.write_text(yaml.safe_dump(build(i, case), sort_keys=False, width=95))
