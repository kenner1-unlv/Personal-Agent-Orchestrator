from pao.processes import background_options


def test_windows_children_have_no_console_without_changing_other_platforms():
    assert background_options("win32") == {"creationflags": 0x08000000}
    assert background_options("linux") == {}
    assert background_options("darwin") == {}
