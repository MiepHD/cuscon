import sys
import tkinter as tk
from PIL import Image, ImageTk
import os

def show_images(path1, path2):
    root = tk.Tk()
    root.title("Konflikt-Analyse")
    
    def load_img(path):
        img = Image.open(path)
        img = img.resize((200, 200))
        return ImageTk.PhotoImage(img)

    img1 = load_img(path1)
    img2 = load_img(path2)

    frame1 = tk.Frame(root)
    frame1.pack(side=tk.LEFT, padx=10, pady=10)
    tk.Label(frame1, text="Neu angefragt (get/):").pack()
    tk.Label(frame1, image=img1).pack()
    
    frame2 = tk.Frame(root)
    frame2.pack(side=tk.LEFT, padx=10, pady=10)
    tk.Label(frame2, text="Existierend (app/):").pack()
    tk.Label(frame2, image=img2).pack()
    
    tk.Button(root, text="Schließen", command=root.destroy).pack(side=tk.BOTTOM, pady=10)
    
    root.mainloop()

if __name__ == "__main__":
    if len(sys.argv) < 3:
        print("Usage: python show_conflict.py <path1> <path2>")
        sys.exit(1)
    show_images(sys.argv[1], sys.argv[2])
