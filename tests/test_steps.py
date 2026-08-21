import time
from unittest.mock import Mock

import pytest

from keep.step.step import Step, StepError, StepType

# constants for on-failure->retry mechanism
RETRY_COUNT = 2
RETRY_INTERVAL = 1


@pytest.fixture
def sample_step():
    context_manager = Mock()
    step_id = "test_step"
    config = {
        "name": "Test Step",
        "provider": {
            "on-failure": {"retry": {"count": RETRY_COUNT, "interval": RETRY_INTERVAL}}
        },
        "throttle": False,
    }
    step_type = StepType.STEP
    provider = Mock()
    provider.expose = Mock(return_value={})
    provider_parameters = {"param1": "value1", "param2": "value2"}

    step = Step(
        context_manager,
        step_id,
        config,
        step_type,
        provider,
        provider_parameters,
    )

    # Mock the context
    step.io_handler.render_context = Mock(
        return_value={"param1": "value1", "param2": "value2"}
    )

    return step


def test_run_single(sample_step):
    # Simulate the result
    sample_step.provider.query = Mock(return_value="result")

    # Run the method
    result = sample_step._run_single()

    # Assertions
    assert result is True  # Action should run successfully
    sample_step.provider.query.assert_called_with(param1="value1", param2="value2")
    assert sample_step.provider.query.call_count == 1


def test_run_single_and_trigger_keep_function(sample_step, mocked_context_manager):
    from unittest.mock import patch

    import keep.functions as keep_functions

    # Save the original function
    original_len_function = keep_functions.len

    # Create a mock that wraps the original function
    mock_len = Mock(side_effect=original_len_function)

    # Patch the function in the module
    with patch("keep.functions.len", mock_len):
        # Providing a sample array of dicts as a context variable
        some_array_of_dicts = [{"key": "value"}]

        # Triggering keep function and passing this dict as an argument
        sample_step.config["if"] = "keep.len({{some_array_of_dicts}}) > 0"

        sample_step.provider.query = Mock(return_value="result")

        context = {"some_array_of_dicts": some_array_of_dicts}
        mocked_context_manager.get_full_context.return_value = context
        sample_step.io_handler.context_manager = mocked_context_manager

        # Run the function that should call keep.len
        sample_step._run_single()

        # Making sure len method from keep's functions collection was triggered
        assert mock_len.call_count == 1


def test_run_single_exception(sample_step):
    # Simulate an exception
    sample_step.provider.query = Mock(side_effect=Exception("Test exception"))

    start_time = time.time()

    # Run the method and expect an exception to be raised
    with pytest.raises(StepError):
        sample_step._run_single()

    end_time = time.time()
    execution_time = end_time - start_time

    # Provider query should be called RETRY_COUNT+1 times
    assert sample_step.provider.query.call_count == RETRY_COUNT + 1

    # _run_single should take around RETRY_COUNT*RETRT_INTERVAL time due to retries
    assert execution_time >= RETRY_COUNT * RETRY_INTERVAL


def test_continue_on_error_default_is_false():
    context_manager = Mock()
    step = Step(
        context_manager,
        "test_step",
        {},
        StepType.STEP,
        Mock(),
        {},
    )
    assert step.continue_on_error is False


def test_continue_on_error_set_to_true():
    context_manager = Mock()
    step = Step(
        context_manager,
        "test_step",
        {"continue_on_error": True},
        StepType.STEP,
        Mock(),
        {},
    )
    assert step.continue_on_error is True


def test_continue_on_error_explicit_false():
    context_manager = Mock()
    step = Step(
        context_manager,
        "test_step",
        {"continue_on_error": False},
        StepType.STEP,
        Mock(),
        {},
    )
    assert step.continue_on_error is False


def _foreach_step(foreach_expr, context):
    context_manager = Mock()
    context_manager.get_full_context = Mock(return_value=context)
    return Step(
        context_manager,
        "test_step",
        {"foreach": foreach_expr},
        StepType.STEP,
        Mock(),
        {},
    )


def test_get_foreach_items_single_reference_resolving_to_zero():
    # a resolved value of 0 is a valid single item to iterate/use, not a
    # signal to fall back to zip() - previously this crashed with
    # "TypeError: 'int' object is not iterable"
    step = _foreach_step(
        "{{ steps.check-count.results }}", {"steps": {"check-count": {"results": 0}}}
    )
    assert step._get_foreach_items() == 0


def test_get_foreach_items_single_reference_resolving_to_false():
    step = _foreach_step(
        "{{ steps.check.results }}", {"steps": {"check": {"results": False}}}
    )
    assert step._get_foreach_items() is False


def test_get_foreach_items_single_reference_resolving_to_a_list():
    items = [1, 2, 3]
    step = _foreach_step(
        "{{ steps.query.results }}", {"steps": {"query": {"results": items}}}
    )
    assert step._get_foreach_items() == items


def test_get_foreach_items_multiple_references_combined_with_and():
    step = _foreach_step(
        "{{ steps.a.results }} && {{ steps.b.results }}",
        {"steps": {"a": {"results": [1, 2]}, "b": {"results": [3, 4]}}},
    )
    assert list(step._get_foreach_items()) == [(1, 3), (2, 4)]
