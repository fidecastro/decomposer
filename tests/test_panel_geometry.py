"""Coordinate math for dragging the movable layer surface.

Imports the toolkit-free module on purpose: the suite must not need GTK."""

import socket
import threading

from opal_c1.geometry import (
    HYPR_CURSOR_REPLY_MAX,
    hypr_cursor_position,
    position_from_cursor,
    position_from_surface_offset,
    preview_correction_flips,
)


def _cursor_server(tmp_path, monkeypatch, reply: bytes):
    signature = "test-instance"
    directory = tmp_path / "hypr" / signature
    directory.mkdir(parents=True)
    path = directory / ".socket.sock"
    server = socket.socket(socket.AF_UNIX)
    server.bind(str(path))
    server.listen(1)
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    monkeypatch.setenv("HYPRLAND_INSTANCE_SIGNATURE", signature)

    def respond():
        try:
            connection, _ = server.accept()
            with connection:
                connection.recv(64)
                try:
                    connection.sendall(reply)
                except OSError:
                    pass
        finally:
            server.close()

    thread = threading.Thread(target=respond)
    thread.start()
    return thread


def test_drag_uses_compositor_cursor_delta_from_fixed_origins():
    assert position_from_cursor(
        panel_origin=(1000, 400),
        cursor_origin=(1220, 450),
        cursor_now=(1460, 525),
    ) == (1240, 475)


def test_drag_math_uses_wayland_logical_pixels_without_dpi_multiplier():
    # On a 2x output this 75-pixel logical move renders as 150 physical pixels
    # for both cursor and panel.  The layer margin must remain 75, not 150.
    assert position_from_cursor((400, 300), (100, 100), (175, 25)) == (475, 225)


def test_drag_without_a_compositor_cursor_follows_the_pointer():
    # The pointer travels 240 px right in three events. Each offset is
    # measured against the surface, which has already followed the earlier
    # ones, so the panel must end 240 px along and not snap back to its origin.
    panel = (1000, 400)
    pointer_in_surface = 20.0  # where the grip was pressed
    start = pointer_in_surface
    for pointer_global in (1100.0, 1180.0, 1260.0):
        offset = pointer_global - panel[0] - start
        panel = position_from_surface_offset(panel, (offset, 0.0))
    assert panel == (1240, 400)


def test_surface_offset_drag_keeps_the_fraction_it_cannot_place():
    # A sub-pixel offset is not lost: the margin stays put, so the same
    # remainder is reported again and added to the next motion.
    assert position_from_surface_offset((400, 300), (0.4, -0.4)) == (400, 300)
    assert position_from_surface_offset((400, 300), (0.4 + 0.3, 0.0)) == (401, 300)


def test_self_preview_orientation_is_independent_of_send_flips():
    for want_mirrored in (False, True):
        for send_horizontal in (False, True):
            for send_vertical in (False, True):
                correction_h, correction_v = preview_correction_flips(
                    want_mirrored, send_horizontal, send_vertical
                )
                # The engine preview already contains SEND. Applying the local
                # correction must leave only the absolute self-view choice.
                assert send_horizontal ^ correction_h == want_mirrored
                assert send_vertical ^ correction_v is False


def test_hypr_cursor_reader_accepts_small_owned_socket_reply(tmp_path, monkeypatch):
    thread = _cursor_server(tmp_path, monkeypatch, b'{"x": 123.5, "y": -40}\n')
    try:
        assert hypr_cursor_position() == (123.5, -40.0)
    finally:
        thread.join(timeout=1)


def test_hypr_cursor_reader_rejects_reply_over_limit(tmp_path, monkeypatch):
    reply = b'{"x": 1, "y": 2, "padding":"' + b"x" * HYPR_CURSOR_REPLY_MAX + b'"}'
    thread = _cursor_server(tmp_path, monkeypatch, reply)
    try:
        assert hypr_cursor_position() is None
    finally:
        thread.join(timeout=1)


def test_backdrop_only_for_a_layer_surface_with_the_preference_on():
    from opal_c1.geometry import backdrop_wanted

    assert backdrop_wanted(True, True, 0)
    assert not backdrop_wanted(False, True, 0)   # ordinary window
    assert not backdrop_wanted(True, False, 0)   # preference off


def test_backdrop_is_down_while_a_file_chooser_is_open():
    from opal_c1.geometry import backdrop_wanted

    # The chooser is a normal window below the backdrop: with the backdrop up,
    # every click meant for the chooser would close the panel instead.
    assert not backdrop_wanted(True, True, 1)
    assert not backdrop_wanted(True, True, 2)
