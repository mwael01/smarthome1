#!/usr/bin/env python3
"""Start the wired camera bridge."""

if __package__:
    from .laptop_uart_face_bridge import main
else:
    from laptop_uart_face_bridge import main

if __name__ == "__main__":
    main()
