"""Tiny recoverable entrypoint copied to /main.py on the Pico.

# OSYN PICO CONTROLLER
"""


def main():
    from osyn_controller.server import build_default_server

    server = build_default_server()
    try:
        server.serve_forever()
    finally:
        if server.controller.hardware._tools is not None:
            server.controller.hardware._tools.stop()


try:
    main()
except KeyboardInterrupt:
    # Ctrl-C intentionally returns to the MicroPython REPL for maintenance.
    pass
except Exception as error:
    # Keep failures observable and return to REPL instead of reboot-looping.
    try:
        import sys

        sys.print_exception(error)
    except Exception:
        print("OSYN controller stopped:", error)
