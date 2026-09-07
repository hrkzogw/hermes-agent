"""Desktop inspection must use the same surface selection as the GUI runtime."""
import sys
from types import SimpleNamespace
from unittest.mock import Mock
from hermes_cli.prompt_size import _build_inspection_agent

def test_desktop_reuses_runtime_selection(monkeypatch):
    ctor = Mock(return_value=object())
    select = Mock(return_value=['skills','terminal','desktop_ui','project'])
    with monkeypatch.context() as context:
        context.setitem(sys.modules,'run_agent',SimpleNamespace(AIAgent=ctor))
        context.setitem(sys.modules,'tui_gateway.server',SimpleNamespace(_load_enabled_toolsets=select))
        context.setattr('hermes_cli.config.load_config',lambda: {'model':{'default':'test'}})
        _build_inspection_agent('desktop')
    select.assert_called_once_with(platform='desktop')
    assert ctor.call_args.kwargs['enabled_toolsets'] == select.return_value
