import sys
import xml.etree.ElementTree as ET

path = sys.argv[1] if len(sys.argv) > 1 else "artifacts/window.xml"
root = ET.parse(path).getroot()
print(f"screen: {root.attrib.get('bounds')}")
print("-" * 90)
for node in root.iter("node"):
    text = node.attrib.get("text", "").strip()
    rid = node.attrib.get("resource-id", "").strip()
    desc = node.attrib.get("content-desc", "").strip()
    cls = node.attrib.get("class", "").strip()
    click = node.attrib.get("clickable", "false")
    bounds = node.attrib.get("bounds", "")
    if text or rid or desc or click == "true":
        flags = []
        if click == "true":
            flags.append("CLICK")
        if node.attrib.get("scrollable") == "true":
            flags.append("SCROLL")
        if node.attrib.get("enabled") == "false":
            flags.append("DISABLED")
        print(f"{bounds:<24} {'|'.join(flags):<12} {cls.split('.')[-1]:<18} text={text!r} rid={rid!r} desc={desc!r}")
