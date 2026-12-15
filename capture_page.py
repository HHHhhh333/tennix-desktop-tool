import os
import subprocess
import sys
import time

ART = os.path.join(os.path.dirname(__file__), "artifacts")
os.makedirs(ART, exist_ok=True)

name = sys.argv[1]
coords = sys.argv[2:4]

if len(coords) == 2:
    subprocess.run(["adb", "shell", "input", "tap", coords[0], coords[1]], check=True)
    time.sleep(1.5)

png = os.path.join(ART, f"{name}.png")
xml = os.path.join(ART, f"{name}.xml")

with open(png, "wb") as f:
    subprocess.run(["adb", "exec-out", "screencap", "-p"], stdout=f, check=True)

subprocess.run(["adb", "shell", "uiautomator", "dump", "/sdcard/window.xml"],
               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
subprocess.run(["adb", "pull", "/sdcard/window.xml", xml],
               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)

print(f"captured: {png}")
print(f"captured: {xml}")
