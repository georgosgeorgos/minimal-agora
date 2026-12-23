"""Curated starter scenario templates for ``minimal-agora init --template``."""

from __future__ import annotations

from typing import Any

from minimal_agora.models import SimMode

TEMPLATE_NAMES = (
    "default",
    "geopolitics",
    "market-shock",
    "policy-debate",
    "tech-adoption",
)


def list_scenario_templates() -> list[dict[str, Any]]:
    """Return metadata and copyable quick-start CLI commands for all built-in templates."""
    import yaml

    items: list[dict[str, Any]] = []
    for tpl in TEMPLATE_NAMES:
        sample_name = "starter" if tpl == "default" else tpl
        cfg = build_scenario_template(sample_name, template=tpl)
        agents = cfg.get("agents") or []
        n_actors = sum(1 for a in agents if a.get("role") == "actor")
        n_evaluators = sum(1 for a in agents if a.get("role") == "constraint_evaluator")
        n_resolvers = sum(1 for a in agents if a.get("role") == "resolver")
        outcome = cfg.get("outcome") or {}
        yaml_file = f"{sample_name}.yaml"
        items.append(
            {
                "name": tpl,
                "title": tpl.replace("-", " ").title(),
                "description": str(cfg.get("description") or ""),
                "mode": str(cfg.get("mode") or "counterfactual"),
                "step_budget": int(cfg.get("step_budget") or 20),
                "n_agents": len(agents),
                "n_actors": n_actors,
                "n_evaluators": n_evaluators,
                "n_resolvers": n_resolvers,
                "n_wildcards": len(cfg.get("wildcards") or []),
                "outcome_question": str(outcome.get("question") or ""),
                "yaml": yaml.dump(cfg, default_flow_style=False, sort_keys=False),
                "commands": {
                    "init": f"minimal-agora init {sample_name} --template {tpl}",
                    "validate": f"minimal-agora validate {yaml_file} --strict",
                    "sweep": (
                        f"minimal-agora sweep {yaml_file} "
                        f"--vary prompt_caching=true,false --vary temperature_start=0.4,1.2 --mock"
                    ),
                    "run": f"minimal-agora run {yaml_file} -n 3 --steps 10 --provider openrouter",
                },
            }
        )
    return items


def build_scenario_template(
    name: str,
    mode: SimMode = SimMode.COUNTERFACTUAL,
    template: str = "default",
) -> dict[str, Any]:
    """Return a ready-to-validate scenario dict for the chosen preset."""
    if template == "geopolitics":
        return _geopolitics_template(name, mode)
    if template == "market-shock":
        return _market_shock_template(name, mode)
    if template == "policy-debate":
        return _policy_debate_template(name, mode)
    if template == "tech-adoption":
        return _tech_adoption_template(name, mode)
    if template == "default":
        return _default_template(name, mode)
    raise ValueError(f"Unknown template: {template}. Choose from: {', '.join(TEMPLATE_NAMES)}")


def _base_config(
    name: str, mode: SimMode, description: str, step_budget: int = 20
) -> dict[str, Any]:
    return {
        "name": name,
        "mode": mode.value,
        "n_trajectories": 5,
        "step_budget": step_budget,
        "review_interval": 5,
        "prompt_caching": True,
        "schema_policy": "reject_type_mismatch",
        "max_parse_retries": 1,
        "description": description,
        "termination": {"max_steps": step_budget},
    }


def _default_template(name: str, mode: SimMode) -> dict[str, Any]:
    cfg = _base_config(name, mode, f"Starter scenario: {name}")
    cfg["initial_state"] = {
        "world": {
            "stability": 0.6,
            "innovation": 0.25,
            "breakthrough": False,
        }
    }
    cfg["rules"] = [
        {
            "name": "gradual_change",
            "description": "State changes should be plausible within a single simulation step.",
            "applies_to": ["actor"],
        }
    ]
    cfg["wildcards_enabled"] = True
    cfg["wildcards"] = [
        {
            "name": "external_shock",
            "probability": 1.0,
            "description": "An unexpected external shock disrupts the current equilibrium.",
            "state_impact": {"world": {"stability": 0.35}},
        }
    ]
    cfg["outcome"] = {
        "question": f"Does {name} reach a breakthrough?",
        "classifier": [
            {
                "name": "breakthrough",
                "condition": {"field": "world.breakthrough", "equals": True},
            },
            {"name": "stagnation", "default": True},
        ],
    }
    if mode == SimMode.POPULATION:
        cfg["entities"] = [
            {
                "name": "population_a",
                "type": "population",
                "state_prefix": "populations.population_a",
                "initial_state": {"strength": 50, "resources": 100},
                "agents": [
                    {
                        "role": "actor",
                        "name": f"{name}_pop_a",
                        "perspective": "You represent population A competing for influence and stability.",
                    }
                ],
                "can_interact_with": ["population_b"],
            },
            {
                "name": "population_b",
                "type": "population",
                "state_prefix": "populations.population_b",
                "initial_state": {"strength": 50, "resources": 100},
                "agents": [
                    {
                        "role": "actor",
                        "name": f"{name}_pop_b",
                        "perspective": "You represent population B pursuing innovation and trade.",
                    }
                ],
                "can_interact_with": ["population_a"],
            },
            {
                "name": "arbiter",
                "type": "resolver",
                "agents": [
                    {
                        "role": "resolver",
                        "name": f"{name}_resolver",
                        "perspective": "You synthesize competing proposals into a coherent step outcome.",
                    }
                ],
            },
        ]
    else:
        cfg["agents"] = [
            {
                "role": "actor",
                "name": f"{name}_catalyst",
                "perspective": "You drive innovation, adaptation, and structural change.",
            },
            {
                "role": "actor",
                "name": f"{name}_stabilizer",
                "perspective": "You represent institutional inertia, resource limits, and equilibrium.",
            },
            {
                "role": "constraint_evaluator",
                "name": f"{name}_evaluator",
                "perspective": "You evaluate proposals for physical plausibility, pacing, and rule compliance.",
            },
            {
                "role": "resolver",
                "name": f"{name}_resolver",
                "perspective": "You synthesize proposals and evaluations into a coherent historical step.",
            },
        ]
    return cfg


def _geopolitics_template(name: str, mode: SimMode) -> dict[str, Any]:
    cfg = _base_config(
        name,
        SimMode.COUNTERFACTUAL if mode == SimMode.POPULATION else mode,
        "Multi-polar diplomatic crisis exploring deterrence, sanctions, and treaty formation.",
        step_budget=25,
    )
    cfg["initial_state"] = {
        "diplomacy": {
            "alliance_cohesion": 0.65,
            "escalation_risk": 0.35,
            "trade_interdependence": 0.55,
            "treaty_signed": False,
            "open_conflict": False,
        }
    }
    cfg["rules"] = [
        {
            "name": "credible_deterrence",
            "description": "Escalation moves raise retaliation risk unless paired with back-channel diplomacy.",
            "applies_to": ["actor"],
        },
        {
            "name": "domestic_constraints",
            "description": "Leaders face economic and coalition limits on rapid policy reversals.",
            "applies_to": ["actor", "resolver"],
        },
    ]
    cfg["wildcards_enabled"] = True
    cfg["wildcards"] = [
        {
            "name": "border_incident",
            "probability": 1.2,
            "description": "An unplanned maritime or border clash spikes crisis alert levels.",
            "state_impact": {"diplomacy": {"escalation_risk": 0.72}},
        },
        {
            "name": "energy_embargo",
            "probability": 0.8,
            "description": "A sudden energy transit disruption pressures coalition solidarity.",
            "state_impact": {"diplomacy": {"trade_interdependence": 0.3}},
        },
    ]
    cfg["agents"] = [
        {
            "role": "actor",
            "name": "diplomatic_corps",
            "perspective": "You seek de-escalation, confidence-building measures, and durable treaties.",
        },
        {
            "role": "actor",
            "name": "defense_hawks",
            "perspective": "You prioritize credible deterrence, forward positioning, and alliance resolve.",
        },
        {
            "role": "actor",
            "name": "economic_sanctions",
            "perspective": "You wield trade leverage, export controls, and financial pressure.",
        },
        {
            "role": "constraint_evaluator",
            "name": "strategic_realism",
            "perspective": "You check proposals for geopolitical realism, pacing, and rule compliance.",
        },
        {
            "role": "resolver",
            "name": "crisis_historian",
            "perspective": "You reconcile competing strategic moves into a coherent diplomatic chronicle.",
        },
    ]
    cfg["termination"] = {
        "max_steps": 25,
        "conditions": [
            {"field": "diplomacy.open_conflict", "equals": True},
            {"field": "diplomacy.treaty_signed", "equals": True},
        ],
    }
    cfg["outcome"] = {
        "question": "Does the geopolitical crisis end in a treaty, armed conflict, or frozen standoff?",
        "classifier": [
            {
                "name": "open_conflict",
                "condition": {"field": "diplomacy.open_conflict", "equals": True},
            },
            {
                "name": "diplomatic_treaty",
                "condition": {"field": "diplomacy.treaty_signed", "equals": True},
            },
            {"name": "frozen_standoff", "default": True},
        ],
    }
    return cfg


def _market_shock_template(name: str, mode: SimMode) -> dict[str, Any]:
    cfg = _base_config(
        name,
        SimMode.COUNTERFACTUAL if mode == SimMode.POPULATION else mode,
        "Financial liquidity and supply-chain contagion stress test.",
        step_budget=20,
    )
    cfg["initial_state"] = {
        "market": {
            "liquidity_index": 0.75,
            "credit_spread_bps": 140.0,
            "consumer_confidence": 0.68,
            "systemic_crisis": False,
            "recovered": False,
        }
    }
    cfg["rules"] = [
        {
            "name": "liquidity_spiral",
            "description": "Sharp drops in liquidity widen credit spreads and depress confidence.",
            "applies_to": ["actor"],
        },
        {
            "name": "policy_lag",
            "description": "Central bank interventions stabilize liquidity before restoring confidence.",
            "applies_to": ["actor", "resolver"],
        },
    ]
    cfg["wildcards_enabled"] = True
    cfg["wildcards"] = [
        {
            "name": "liquidity_freeze",
            "probability": 1.0,
            "description": "Interbank funding dries up following a major counterparty default.",
            "state_impact": {"market": {"liquidity_index": 0.35, "credit_spread_bps": 420.0}},
        },
        {
            "name": "supply_bottleneck",
            "probability": 0.8,
            "description": "A critical shipping corridor stalls, spiking input costs.",
            "state_impact": {"market": {"consumer_confidence": 0.45}},
        },
    ]
    cfg["agents"] = [
        {
            "role": "actor",
            "name": "central_bank",
            "perspective": "You deploy liquidity facilities, rate adjustments, and forward guidance.",
        },
        {
            "role": "actor",
            "name": "institutional_funds",
            "perspective": "You manage risk, de-lever under stress, and re-enter when spreads normalize.",
        },
        {
            "role": "actor",
            "name": "supply_chain_forces",
            "perspective": "You model real-economy production, inventories, and price pass-through.",
        },
        {
            "role": "constraint_evaluator",
            "name": "macro_plausibility",
            "perspective": "You enforce macroeconomic consistency and realistic per-step market moves.",
        },
        {
            "role": "resolver",
            "name": "market_arbiter",
            "perspective": "You synthesize policy, capital flows, and real-economy impacts each period.",
        },
    ]
    cfg["outcome"] = {
        "question": "Does the financial system absorb the shock, recover, or enter systemic crisis?",
        "classifier": [
            {
                "name": "systemic_crisis",
                "condition": {"field": "market.systemic_crisis", "equals": True},
            },
            {
                "name": "soft_landing",
                "condition": {"field": "market.recovered", "equals": True},
            },
            {"name": "prolonged_volatility", "default": True},
        ],
    }
    return cfg


def _policy_debate_template(name: str, mode: SimMode) -> dict[str, Any]:
    cfg = _base_config(
        name,
        SimMode.COUNTERFACTUAL if mode == SimMode.POPULATION else mode,
        "Regulatory and public-trust dynamics around an emerging technology policy.",
        step_budget=20,
    )
    cfg["initial_state"] = {
        "policy": {
            "public_trust": 0.52,
            "innovation_velocity": 0.70,
            "compliance_rate": 0.35,
            "consensus_enacted": False,
            "moratorium": False,
        }
    }
    cfg["rules"] = [
        {
            "name": "legitimacy_constraint",
            "description": "Enforceable regulation requires both public trust and technical feasibility.",
            "applies_to": ["actor", "resolver"],
        }
    ]
    cfg["wildcards_enabled"] = True
    cfg["wildcards"] = [
        {
            "name": "public_incident",
            "probability": 1.0,
            "description": "A high-profile deployment failure triggers urgent legislative hearings.",
            "state_impact": {"policy": {"public_trust": 0.28}},
        },
        {
            "name": "independent_audit_breakthrough",
            "probability": 0.8,
            "description": "Open evaluation benchmarks make compliance verification cheap and transparent.",
            "state_impact": {"policy": {"compliance_rate": 0.72}},
        },
    ]
    cfg["agents"] = [
        {
            "role": "actor",
            "name": "industry_coalition",
            "perspective": "You advocate for flexible standards that preserve innovation velocity.",
        },
        {
            "role": "actor",
            "name": "civic_advocates",
            "perspective": "You push for accountability, transparency, and strong safety guardrails.",
        },
        {
            "role": "actor",
            "name": "regulatory_agency",
            "perspective": "You craft enforceable rules balancing safety, capacity, and adoption.",
        },
        {
            "role": "constraint_evaluator",
            "name": "institutional_check",
            "perspective": "You verify political and administrative plausibility of proposed policy shifts.",
        },
        {
            "role": "resolver",
            "name": "policy_arbiter",
            "perspective": "You synthesize stakeholder negotiations into concrete governance outcomes.",
        },
    ]
    cfg["outcome"] = {
        "question": "Does the debate yield balanced consensus, a moratorium, or regulatory gridlock?",
        "classifier": [
            {
                "name": "balanced_consensus",
                "condition": {"field": "policy.consensus_enacted", "equals": True},
            },
            {
                "name": "moratorium",
                "condition": {"field": "policy.moratorium", "equals": True},
            },
            {"name": "regulatory_gridlock", "default": True},
        ],
    }
    return cfg


def _tech_adoption_template(name: str, mode: SimMode) -> dict[str, Any]:
    cfg = _base_config(
        name,
        SimMode.COUNTERFACTUAL if mode == SimMode.POPULATION else mode,
        "Frontier technology diffusion, network effects, and standard-setting competition.",
        step_budget=20,
    )
    cfg["initial_state"] = {
        "ecosystem": {
            "adoption_pct": 8.0,
            "infrastructure_readiness": 0.42,
            "switching_cost": 0.70,
            "dominant_standard": False,
        }
    }
    cfg["rules"] = [
        {
            "name": "network_effects",
            "description": "Adoption accelerates once infrastructure readiness rises and switching costs fall.",
            "applies_to": ["actor"],
        }
    ]
    cfg["wildcards_enabled"] = True
    cfg["wildcards"] = [
        {
            "name": "open_standard_release",
            "probability": 1.0,
            "description": "An open-source reference stack slashes integration and switching costs.",
            "state_impact": {"ecosystem": {"switching_cost": 0.30}},
        },
        {
            "name": "security_breach",
            "probability": 0.8,
            "description": "A widely publicized vulnerability slows enterprise rollout.",
            "state_impact": {"ecosystem": {"infrastructure_readiness": 0.25}},
        },
    ]
    cfg["agents"] = [
        {
            "role": "actor",
            "name": "early_adopters",
            "perspective": "You experiment aggressively, build tooling, and champion new workflows.",
        },
        {
            "role": "actor",
            "name": "incumbent_ecosystems",
            "perspective": "You defend installed bases through bundling, compliance, and reliability.",
        },
        {
            "role": "actor",
            "name": "open_source_commons",
            "perspective": "You commoditize layers, publish interoperable specs, and lower barriers.",
        },
        {
            "role": "constraint_evaluator",
            "name": "diffusion_check",
            "perspective": "You enforce realistic S-curve adoption pacing and infrastructure constraints.",
        },
        {
            "role": "resolver",
            "name": "tech_historian",
            "perspective": "You integrate ecosystem shifts into a coherent market diffusion narrative.",
        },
    ]
    cfg["outcome"] = {
        "question": "Does the technology cross the chasm to become a dominant standard?",
        "classifier": [
            {
                "name": "dominant_standard",
                "condition": {"field": "ecosystem.dominant_standard", "equals": True},
            },
            {
                "name": "mainstream_traction",
                "condition": {"field": "ecosystem.adoption_pct", "greater_than": 50.0},
            },
            {"name": "niche_stagnation", "default": True},
        ],
    }
    return cfg
