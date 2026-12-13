"""Behavioural tests for nodes, chains and layers."""

import threading

import pytest

from streamgraph import Chain, Layer, Node, node


@node()
def add(a, b):
    """Add two numbers."""
    return a + b


@node()
def inc(x):
    """Increment a number."""
    return x + 1


@node()
def double(x):
    """Double a number."""
    return x * 2


@node()
def total(*args):
    """Sum every positional argument."""
    return sum(args)


def test_node_metadata():
    """A node exposes name, args and description from the function."""
    assert isinstance(add, Node)
    assert add.name == "add"
    assert add.args == ["a", "b"]
    assert add.description == "Add two numbers."


def test_node_call_positional_and_keyword():
    """Nodes accept positional and keyword arguments."""
    assert add(1, 2) == 3
    assert add(a=1, b=2) == 3
    assert add(1, b=5) == 6


def test_node_drops_extra_arguments():
    """Arguments the function does not declare are ignored."""
    assert inc(1, 2, 3) == 2
    assert inc(x=1, y=2) == 2


def test_chain_sequential():
    """`>>` runs nodes in order and passes results along."""
    chain = inc >> double >> inc
    assert isinstance(chain, Chain)
    assert chain(1) == 5


def test_chain_lshift():
    """`<<` prepends nodes to a chain."""
    chain = double << inc
    assert chain(1) == 4


def test_chain_tuple_and_dict_results_are_unpacked():
    """List/tuple results become *args and dict results become **kwargs."""

    @node()
    def pair(x):
        return x, x + 1

    @node()
    def as_dict(x):
        return {"a": x, "b": 10}

    assert (pair >> add)(1) == 3
    assert (as_dict >> add)(1) == 11


def test_layer_list_runs_all_nodes():
    """A list in a chain becomes a parallel layer returning a list."""
    chain = inc >> [double, inc] >> total
    assert chain(1) == 4 + 3


def test_layer_dict_returns_dict():
    """A dict layer returns a dict keyed like its nodes."""
    layer = Layer({"d": double, "i": inc})
    assert layer(3) == {"d": 6, "i": 4}


def test_layer_runs_in_parallel():
    """Layer nodes run concurrently."""
    barrier = threading.Barrier(2, timeout=5)

    @node()
    def wait_a(x):
        barrier.wait()
        return x

    @node()
    def wait_b(x):
        barrier.wait()
        return x

    assert Layer([wait_a, wait_b])(1) == [1, 1]


def test_layer_is_reusable():
    """A layer can be called many times."""
    layer = Layer([inc, double])
    for i in range(50):
        assert layer(i) == [i + 1, i * 2]


def test_nested_layers_in_chains():
    """Chains inside layers inside chains work."""
    branch = inc >> [double, inc] >> total
    chain = inc >> [branch, double] >> total
    assert chain(1) == ((2 + 1) * 2 + (2 + 1 + 1)) + 4


def test_layer_rejects_nested_layers():
    """Layers cannot contain layers."""
    with pytest.raises(AssertionError):
        Layer([Layer([inc, double]), inc])


def test_layer_rejects_nested_layers_in_dict():
    """Layers given as dict cannot contain layers either."""
    with pytest.raises(AssertionError):
        Layer({"a": Layer([inc, double]), "b": inc})


def test_chain_requires_base_instances():
    """Plain callables are rejected."""
    with pytest.raises(TypeError):
        inc >> (lambda x: x)  # noqa: B018


def test_same_node_twice_gets_distinct_ids():
    """Reusing a node in a chain clones it with a new id."""
    chain = inc >> inc >> inc
    ids = [n.id for n in chain._nodes]
    assert len(set(ids)) == 3
    assert chain(0) == 3


def test_chain_does_not_mutate_operands():
    """Building a chain leaves the original nodes untouched."""
    original_id = inc.id
    _ = inc >> double
    assert inc.id == original_id


def test_chain_rename():
    """`chain | "name"` returns a renamed copy."""
    chain = inc >> double
    named = chain | "pipeline"
    assert named.name == "pipeline"
    assert chain.name == "Chain"
    assert named(1) == 4


def test_chain_getitem_setitem():
    """Chains support indexing and replacement."""
    chain = inc >> double
    assert chain[0].name == "inc"
    chain[1] = inc
    assert chain(1) == 3


def test_errors_propagate():
    """Exceptions raised inside nodes reach the caller."""

    @node()
    def boom(x):
        raise ValueError("bad")

    with pytest.raises(ValueError, match="bad"):
        (inc >> boom)(1)


def test_bound_method_nodes_are_not_deep_copied():
    """Nodes wrapping methods keep pointing to the same object."""

    class Client:
        def __init__(self):
            self.lock = threading.Lock()
            self.calls = 0

        def call(self, x):
            self.calls += 1
            return x

    client = Client()
    chain = Node(client.call) >> inc
    assert chain(1) == 2
    assert client.calls == 1


def test_show_returns_mermaid():
    """`show` renders a mermaid flowchart."""
    text = (inc >> [double, inc] >> total).show()
    assert text.startswith("flowchart TB;")
    assert "inc" in text and "double" in text and "total" in text


def test_save_offline_formats(tmp_path):
    """Diagrams are saved as Mermaid, Markdown and HTML without network."""
    chain = (inc >> [double, inc] >> total) | "demo"
    chain.save(str(tmp_path / "d.mmd"))
    chain.save(str(tmp_path / "d.md"))
    chain.save(str(tmp_path / "d.html"))
    mmd = (tmp_path / "d.mmd").read_text()
    assert mmd.startswith("flowchart TB;")
    assert (tmp_path / "d.md").read_text().startswith("```mermaid\n")
    page = (tmp_path / "d.html").read_text()
    assert "<title>demo</title>" in page and "flowchart TB;" in page
    with pytest.raises(ValueError):
        chain.save(str(tmp_path / "d.pdf"))
