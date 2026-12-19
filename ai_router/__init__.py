"""AI CLI Router: selezione intelligente e avvio in streaming di CLI AI."""

from ai_router.classifier import (
    Classifier,
    EffortLevel,
    ModelClassifier,
    ModelTier,
    RouteContext,
    RuleBasedClassifier,
    TaskKind,
    TaskRequirements,
    build_classifier,
)
from ai_router.config import (
    AppConfig,
    ConfigError,
    ModelsConfig,
    PlanningConfig,
    load_config,
    set_classifier_provider_model,
    set_cli_enabled,
    set_cli_model,
)
from ai_router.models import (
    ModelResolution,
    NewModelFamily,
    parse_model_catalog,
    parse_model_id,
    resolve_models,
)
from ai_router.planner import (
    AnswerItem,
    BriefExecutionResult,
    BriefOutput,
    BriefQuestion,
    PlanExecutionResult,
    PlannerError,
    PlannerInterruptedError,
    PlanOutput,
    PlanStep,
    TechnicalChoice,
    run_brief,
    run_plan,
)
from ai_router.process import Invocation, ProcessResult, run_process
from ai_router.registry import AdapterRegistry, create_default_registry
from ai_router.router import NoAvailableCliError, Route, Router

__all__ = [
    "AdapterRegistry",
    "AnswerItem",
    "AppConfig",
    "BriefExecutionResult",
    "BriefOutput",
    "BriefQuestion",
    "Classifier",
    "ConfigError",
    "EffortLevel",
    "Invocation",
    "ModelClassifier",
    "ModelResolution",
    "ModelTier",
    "ModelsConfig",
    "NewModelFamily",
    "NoAvailableCliError",
    "PlanExecutionResult",
    "PlanOutput",
    "PlanStep",
    "PlannerError",
    "PlannerInterruptedError",
    "PlanningConfig",
    "ProcessResult",
    "Route",
    "RouteContext",
    "Router",
    "RuleBasedClassifier",
    "TaskKind",
    "TaskRequirements",
    "TechnicalChoice",
    "build_classifier",
    "create_default_registry",
    "load_config",
    "parse_model_catalog",
    "parse_model_id",
    "resolve_models",
    "run_brief",
    "run_plan",
    "run_process",
    "set_classifier_provider_model",
    "set_cli_enabled",
    "set_cli_model",
]

__version__ = "0.5.0"
