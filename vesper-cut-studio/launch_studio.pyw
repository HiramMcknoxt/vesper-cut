# VESPER - the evening watch
# Vesper Cut Studio launcher, for Corey Spangler - Cabot, Arkansas
# Double-click this file: it starts the Studio server on this PC and
# opens it in the browser. Keep the little window open while you work;
# closing it (or the Stop button) shuts the Studio down.
import os
import sys
import threading
import webbrowser

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
PORT = 8765
URL = "http://127.0.0.1:%d/" % PORT


def main():
    import tkinter as tk
    from http.server import ThreadingHTTPServer
    import vesper_cut_studio as studio

    os.makedirs(studio.SESSIONS_DIR, exist_ok=True)
    try:
        srv = ThreadingHTTPServer(("127.0.0.1", PORT), studio.Handler)
    except OSError:
        # Already running - just open the page.
        webbrowser.open(URL)
        return
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()

    root = tk.Tk()
    root.title("Vesper Cut Studio")
    root.geometry("340x170")
    root.configure(bg="#101216")
    lbl = tk.Label(root, text="Vesper Cut Studio is running",
                   fg="#e8e8e8", bg="#101216",
                   font=("Segoe UI", 13, "bold"))
    lbl.pack(pady=(18, 2))
    sub = tk.Label(root,
                   text=URL + "\nKeep this window open while you cut.\n"
                   "Sessions land in the sessions folder beside the app.",
                   fg="#9a8f6a", bg="#101216", font=("Segoe UI", 9))
    sub.pack(pady=(0, 10))

    def open_page():
        webbrowser.open(URL)

    def stop():
        srv.shutdown()
        root.destroy()

    btns = tk.Frame(root, bg="#101216")
    btns.pack()
    tk.Button(btns, text="Open the Studio", command=open_page,
              font=("Segoe UI", 11)).pack(side="left", padx=6)
    tk.Button(btns, text="Stop", command=stop,
              font=("Segoe UI", 11)).pack(side="left", padx=6)
    root.protocol("WM_DELETE_WINDOW", stop)
    root.after(600, open_page)
    root.mainloop()


if __name__ == "__main__":
    main()
