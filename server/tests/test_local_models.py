import threading

import pytest

from server.clients.local_client.local_models import LocalModels


class Model:
    """A stand-in for a diffusers pipeline: records whether its offload hooks were removed."""

    def __init__(self, name):
        self.name = name
        self.freed = False

    def remove_all_hooks(self):
        self.freed = True


class Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def pool(clock):
    pool = LocalModels(idle_seconds=600, clock=clock)
    yield pool
    pool.unload()


def loader(model, calls):
    def load():
        calls.append(model.name)
        return model

    return load


def test_a_model_is_loaded_once_and_reused(pool):
    image, calls = Model("image"), []

    for _ in range(2):
        with pool.use("image", loader(image, calls)) as model:
            assert model is image

    assert calls == ["image"]
    assert pool.loaded == "image"


def test_another_model_unloads_the_first(pool):
    image, music, calls = Model("image"), Model("music"), []
    with pool.use("image", loader(image, calls)):
        pass

    with pool.use("music", loader(music, calls)) as model:
        assert model is music
        assert image.freed and not music.freed

    assert (calls, pool.loaded) == (["image", "music"], "music")


def test_an_idle_model_is_unloaded_after_the_idle_time(pool, clock):
    image = Model("image")
    with pool.use("image", loader(image, [])):
        pass

    clock.now = 599
    assert not pool.unload_idle()
    assert pool.loaded == "image"

    clock.now = 600
    assert pool.unload_idle()
    assert (pool.loaded, image.freed) == (None, True)
    assert not pool.unload_idle()


def test_each_use_restarts_the_idle_time(pool, clock):
    image = Model("image")
    with pool.use("image", loader(image, [])):
        pass
    clock.now = 500
    with pool.use("image", loader(image, [])):
        pass

    clock.now = 900
    assert not pool.unload_idle()


def test_a_failed_load_leaves_nothing_loaded(pool):
    image, calls = Model("image"), []
    with pool.use("image", loader(image, calls)):
        pass

    def fail():
        raise RuntimeError("out of memory")

    with pytest.raises(RuntimeError, match="out of memory"), pool.use("music", fail):
        pass

    # The image model was unloaded to make room, and nothing took its place.
    assert (pool.loaded, image.freed) == (None, True)
    with pool.use("image", loader(image, calls)):
        pass
    assert calls == ["image", "image"]


def test_a_second_caller_waits_until_the_first_is_done(pool):
    image, music, calls = Model("image"), Model("music"), []
    using, done = threading.Event(), threading.Event()

    def first():
        with pool.use("image", loader(image, calls)):
            using.set()
            done.wait()

    thread = threading.Thread(target=first)
    thread.start()
    using.wait()

    def second_use():
        with pool.use("music", loader(music, calls)):
            pass

    second = threading.Thread(target=second_use)
    second.start()

    # While the image model is in use, the music model can't replace it.
    assert calls == ["image"] and not image.freed
    done.set()
    thread.join()
    second.join()
    assert calls == ["image", "music"] and image.freed
