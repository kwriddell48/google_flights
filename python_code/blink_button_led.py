"""
Raspberry Pi (BCM pin numbering):
- Blink two LEDs together continuously
- Light a third LED only while a button is held down (momentary)

Default wiring (matches README):
- LED1: GPIO17 -> resistor (220–330Ω) -> LED anode; LED cathode -> GND
- LED2: GPIO27 -> resistor (220–330Ω) -> LED anode; LED cathode -> GND
- LED3: GPIO22 -> resistor (220–330Ω) -> LED anode; LED cathode -> GND
- Button (active-high): GPIO23 -> button -> 3.3V, with pulldown resistor from GPIO23 -> GND
"""

from __future__ import annotations

from signal import pause

from gpiozero import Button, LED, LEDBoard

# -------- Pin configuration (BCM / GPIO numbers) --------
LED1_PIN = 17
LED2_PIN = 27
LED3_PIN = 22
BUTTON_PIN = 23

# -------- Blink timing (seconds) --------
BLINK_ON_TIME = 0.5
BLINK_OFF_TIME = 0.5


def main() -> None:
    # Blink LED1 + LED2 together (LEDBoard keeps them synchronized)
    blink_leds = LEDBoard(LED1_PIN, LED2_PIN)
    blink_leds.blink(on_time=BLINK_ON_TIME, off_time=BLINK_OFF_TIME, background=True)

    # LED3 lights while button is pressed
    button_led = LED(LED3_PIN)
    button_led.off()

    # Active-high button with pulldown (GPIO reads 1 when pressed)
    button = Button(BUTTON_PIN, pull_up=False, bounce_time=0.05)
    button.when_pressed = button_led.on
    button.when_released = button_led.off

    try:
        # Keep the program running; press Ctrl+C to exit.
        pause()
    finally:
        # Best-effort cleanup
        button.when_pressed = None
        button.when_released = None
        button_led.off()
        blink_leds.off()
        button.close()
        button_led.close()
        blink_leds.close()


if __name__ == "__main__":
    main()

