"""Composition-based controllers for StudioMainWindow."""

from edgeai_studio.controllers.deploy_controller import DeployController
from edgeai_studio.controllers.import_controller import ImportController
from edgeai_studio.controllers.train_controller import TrainController

__all__ = ("ImportController", "TrainController", "DeployController")
