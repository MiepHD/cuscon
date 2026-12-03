import sys
import re
import os
from os.path import exists

appfilter = ""
conflict = ""
projectpath = os.path.join(os.path.dirname(os.path.abspath(__file__)), "../.")
with open(os.path.join(projectpath, "app/src/main/res/xml/appfilter.xml"), encoding="utf-8") as f1:
    already = f1.read()
    with open("appfilter.xml", encoding="utf-8") as f:
        for line in f.readlines():
            if ("<item" in line):
                line = re.sub(r"[\\\t]+", "", line)
                find = re.sub(r'drawable=".*?\n', "", line)
                name = re.search('(?<=e=").*?(?=")', line).group()
                if (exists(name + ".png") or exists(name + ".webp") or exists(name + ".svg")):
                    if (find in already):
                        appfilter = appfilter + name + '\n'
                    if (exists(os.path.join(projectpath, "app/src/foss/res/drawable-nodpi/" + name + ".webp")) and not name in appfilter):
                        conflict = conflict + name + '\n'

if (len(sys.argv) > 1):
    if (sys.argv[1]=="-rmaa"):
        for file in appfilter.split("\n"):
            if (file != ""):
                print("Deleting " + file)
                os.remove(file + ".png")
    elif (sys.argv[1]=="-rmcon"):
        for file in conflict.split("\n"):
            if (file != "" and exists("get/" + file + ".png")):
                print("Deleting " + file)
                os.remove("get/" + file + ".png")
else:
    print("Already added:")
    print(appfilter)
    print("Conflicts:")
    print(conflict)