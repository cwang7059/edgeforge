"""Composition-based controllers for StudioMainWindow."""

from edgeai_studio.controllers.ai_controller import AiController
from edgeai_studio.controllers.deploy_controller import DeployController
from edgeai_studio.controllers.history_controller import HistoryController
from edgeai_studio.controllers.import_controller import ImportController
from edgeai_studio.controllers.label_io_controller import LabelIoController
from edgeai_studio.controllers.manage_controller import ManageController
from edgeai_studio.controllers.train_controller import TrainController

__all__ = (
    "AiController",
    "ImportController",
    "LabelIoController",
    "TrainController",
    "DeployController",
    "HistoryController",
    "ManageController",
)
