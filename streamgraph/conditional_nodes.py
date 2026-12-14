"""This module defines specialized conditional node classes.

the computational pipeline. These classes extend the base
`Node` class from the base module.

Classes:
    IfNode: A specialized type of Node that adds conditional logic.
            It evaluates a condition, and based on the
            result, it executes either the `true_node` or the `false_node`.

    LoopNode: A specialized type of Node that represents looping logic.
              It iterates over the `loop_node` for
              a specified number of times or until a condition is met.

Decorators:
    @ifnode: A decorator that allows a function to be wrapped in an IfNode.
             It accepts a condition, a `true_node`,
             and a `false_node` for conditional execution within a chain.

    @loopnode: A decorator that allows a function to be wrapped in a LoopNode.
               It accepts a `loop_node` for
               repeated execution and loop iteration logic.

This module is designed to extend the basic pipeline
structure with conditional and looping nodes, making
it possible to create dynamic, branching, and iterative processes.
"""

from typing import Optional, TypeVar

from .components import logger, Any
from .components import Callable, Base, Node
from .components import _check_input_node, _record_failure
from .components import _resolve, _spread
from .tracing import _span, _record_output

_I = TypeVar("_I", bound="IfNode")
_LN = TypeVar("_LN", bound="LoopNode")


def ifnode(
    true_node: "Base", false_node: "Base"
) -> Callable[[Callable[..., Any]], "IfNode"]:
    """Create a `IfNode` instance.

    This function wraps a callable function into a `IfNode`.

    Returns:
        Callable: A function that takes a callable `func` and
        returns a `IfNode` instance.
    """

    def run_node(
        func: Callable, true_node=true_node, false_node=false_node
    ) -> "IfNode":
        return IfNode(func, true_node=true_node, false_node=false_node)

    return run_node


def loopnode(
    loop_node: "Base", max_iterations: Optional[int] = None
) -> Callable[[Callable[..., Any]], "LoopNode"]:
    """Create a `LoopNode` instance.

    This function wraps a callable function into a `LoopNode`.

    Args:
        loop_node (Base): The node or chain to repeat.
        max_iterations (Optional[int]): Raise ``RuntimeError`` instead of
            looping forever after this many iterations. Recommended for
            chains exposed as tools to an LLM.

    Returns:
        Callable: A function that takes a callable `func` and
        returns a `LoopNode` instance.
    """

    def run_node(func: Callable) -> "LoopNode":
        return LoopNode(
            func, loop_node=loop_node, max_iterations=max_iterations
        )

    return run_node


class IfNode(Node):
    """A class representing a ifnode in a chain.

    This class extends the `Node` class to include conditional logic.
    It allows for branching in a chain by
    executing either a `true_node` or a `false_node` depending on
    the boolean result of the function.

    Attributes:
        true_node (Base): The node to execute if
            the condition evaluates to True.
        false_node (Base): The node to execute if
            the condition evaluates to False.

    Methods:
        __init__(func, true_node, false_node):
            Initializes a IfNode instance with a callable function
            and two possible nodes for execution.

        __call__(*args, **kwargs):
            Executes the conditional logic by evaluating the function
            and executing the appropriate node.

        __repr__():
            Returns a string representation of the if node, including
            its ID, arguments, name, and description.
    """

    def __init__(self, func: Callable, true_node: Base, false_node: Base):
        """Initialize a IfNode instance.

        Args:
            func (Callable): The function that determines
                the condition for branching.
            true_node (Union[Base]): The node to execute if
                the function's result is True.
            false_node (Union[Base]): The node to execute
                if the function's result is False.

        Attributes:
            true_node (Base): A deep copy of the true_node
                with a new unique ID.
            false_node (Base): A deep copy of the false_node
                with a new unique ID.
        """
        super().__init__(func)
        self._node_type = "IfNode"
        _check_input_node([true_node, false_node])
        self.true_node = true_node._clone()
        self.false_node = false_node._clone()

    def _clone(self: _I) -> _I:
        """Return a copy of the node whose branches are cloned too."""
        clone = super()._clone()
        clone.true_node = self.true_node._clone()
        clone.false_node = self.false_node._clone()
        return clone

    def _check(self, res: Any) -> bool:
        """Validate the condition result."""
        if not isinstance(res, bool):
            raise AssertionError(
                "The output of IfNode's function must be boolean"
            )
        logger.debug(
            "Execute %s Node",
            str(res),
            extra={"id": self.id, "name_class": self.name},
        )
        return res

    def __call__(self, *args, **kwargs) -> Any:
        """Execute the conditional logic.

        The condition function receives the arguments it declares; the
        chosen branch receives all the arguments.

        Args:
            *args: Positional arguments to pass to the function and nodes.
            **kwargs: Keyword arguments to pass to the function and nodes.

        Returns:
            Any: The result of the true_node or the false_node.

        Raises:
            AssertionError: If the function's output is not a boolean.
        """
        with _span(self, args, kwargs) as span:
            try:
                logger.debug(
                    "Start IfNode",
                    extra={"id": self.id, "name_class": self.name},
                )
                call_args, call_kwargs = self._bind(args, kwargs)
                res = self._check(
                    _resolve(self.func(*call_args, **call_kwargs))
                )
                branch = self.true_node if res else self.false_node
                result = branch(*args, **kwargs)
                logger.debug(
                    "End IfNode",
                    extra={"id": self.id, "name_class": self.name},
                )
                return _record_output(span, result)
            except Exception as e:
                _record_failure(e, self)
                raise

    async def acall(self, *args, **kwargs) -> Any:
        """Execute the conditional logic asynchronously.

        Args:
            *args: Positional arguments to pass to the function and nodes.
            **kwargs: Keyword arguments to pass to the function and nodes.

        Returns:
            Any: The result of the true_node or the false_node.
        """
        with _span(self, args, kwargs) as span:
            try:
                res = self._check(await Node.acall(self, *args, **kwargs))
                branch = self.true_node if res else self.false_node
                result = await branch.acall(*args, **kwargs)
                return _record_output(span, result)
            except Exception as e:
                _record_failure(e, self)
                raise


class LoopNode(Node):
    """A class representing a loop node.

    This class extends the `Node` class to include looping logic.
    It executes a `loop_node` in each iteration until
    the `condition_func` returns True. The loop continues
    to execute `loop_node` with the result of the previous
    execution until the condition is satisfied.

    Attributes:
        loop_node (Base): The node to execute in each iteration of the loop.
        condition_func (Callable): A function that determines when
            to stop the loop.
            It is called with the result of
            the `loop_node` execution and should return a boolean value.

    Methods:
        __init__(condition_func, loop_node):
            Initializes a LoopNode instance with a callable function
            and a node to execute in the loop.

        __call__(*args, **kwargs):
            Executes the loop node repeatedly until the condition
            function returns True.

        __repr__():
            Returns a string representation of the loop node,
            including its ID and name.
    """

    def __init__(
        self,
        condition_func: Callable,
        loop_node: Base,
        max_iterations: Optional[int] = None,
    ) -> None:
        """Initialize a LoopNode instance.

        Args:
            condition_func (Callable): A function that receives the result of
                the `loop_node` and returns a boolean
                indicating whether the loop should continue or stop.
            loop_node (Base): The node to execute in each iteration
                of the loop. This node is executed repeatedly
                until `condition_func` returns True.
            max_iterations (Optional[int]): Optional iteration limit.

        Attributes:
            loop_node (Base): A deep copy of the `loop_node`
                with a new unique ID.
                The node's `_nodes` attribute,
                if present, is reset with new IDs.
        """
        super().__init__(condition_func)
        self._node_type = "LoopNode"
        _check_input_node([loop_node])
        self.loop_node = loop_node._clone()
        self.max_iterations = max_iterations

    def _clone(self: _LN) -> _LN:
        """Return a copy of the node whose loop body is cloned too."""
        clone = super()._clone()
        clone.loop_node = self.loop_node._clone()
        return clone

    def _done(self, result: Any) -> bool:
        """Evaluate the stop condition on a loop result."""
        cond_args, cond_kwargs = _spread(result)
        return bool(_resolve(self.func(*cond_args, **cond_kwargs)))

    def _guard(self, iteration: int) -> None:
        """Stop runaway loops when ``max_iterations`` is set."""
        logger.debug(
            "Iteration %s",
            str(iteration),
            extra={"id": self.id, "name_class": self.name},
        )
        if (
            self.max_iterations is not None
            and iteration >= self.max_iterations
        ):
            raise RuntimeError(
                f"LoopNode '{self.name}' did not finish within "
                f"{self.max_iterations} iterations"
            )

    def __call__(self, *args, **kwargs) -> Any:
        """Execute the loop node.

        The loop body runs first with the given arguments, then again with
        its own previous result, until the condition function, called
        with the result, returns True.

        Args:
            *args: Positional arguments to pass to the loop node.
            **kwargs: Keyword arguments to pass to the loop node.

        Returns:
            Any: The result of the last execution of `loop_node`.

        Raises:
            RuntimeError: If ``max_iterations`` is exceeded.
        """
        with _span(self, args, kwargs) as span:
            try:
                logger.debug(
                    "Start LoopNode",
                    extra={"id": self.id, "name_class": self.name},
                )
                self._guard(0)
                result = self.loop_node(*args, **kwargs)
                iteration = 1
                while not self._done(result):
                    self._guard(iteration)
                    next_args, next_kwargs = _spread(result)
                    result = self.loop_node(*next_args, **next_kwargs)
                    iteration += 1
                logger.debug(
                    "End LoopNode",
                    extra={"id": self.id, "name_class": self.name},
                )
                return _record_output(span, result)
            except Exception as e:
                _record_failure(e, self)
                raise

    async def acall(self, *args, **kwargs) -> Any:
        """Execute the loop node asynchronously.

        Args:
            *args: Positional arguments to pass to the loop node.
            **kwargs: Keyword arguments to pass to the loop node.

        Returns:
            Any: The result of the last execution of `loop_node`.
        """
        with _span(self, args, kwargs) as span:
            try:
                self._guard(0)
                result = await self.loop_node.acall(*args, **kwargs)
                iteration = 1
                while True:
                    cond_args, cond_kwargs = _spread(result)
                    if self.is_async:
                        done = await self.func(*cond_args, **cond_kwargs)
                    else:
                        done = self.func(*cond_args, **cond_kwargs)
                    if done:
                        break
                    self._guard(iteration)
                    result = await self.loop_node.acall(
                        *cond_args, **cond_kwargs
                    )
                    iteration += 1
                return _record_output(span, result)
            except Exception as e:
                _record_failure(e, self)
                raise
