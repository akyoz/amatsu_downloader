import tkinter as tk
from tkinter import messagebox
from pathlib import Path
from PIL import Image, ImageTk

class ImageGalleryWindow(tk.Toplevel):
    def __init__(self, master, album_path):
        super().__init__(master)
        self.album_path = Path(album_path)
        
        if not self.album_path.is_dir():
            messagebox.showerror("エラー", f"ディレクトリが見つかりません:\n{self.album_path}", parent=self)
            self.destroy()
            return
            
        self.title(f"画像ビューア - {self.album_path.name}")
        self.geometry("1024x768")
        
        self.image_files = sorted([p for p in self.album_path.iterdir() if p.suffix.lower() in ('.png', '.jpg', '.jpeg', '.gif', '.bmp')])
        
        if not self.image_files:
            messagebox.showinfo("情報", "このアルバムには表示できる画像がありません。", parent=self)
            self.destroy()
            return
            
        self.current_image_index = 0

        # --- Widgets ---
        self.main_canvas = tk.Canvas(self, bg="black")
        self.main_canvas.pack(fill="both", expand=True)
        control_frame = tk.Frame(self)
        control_frame.pack(fill="x", pady=5)
        self.prev_button = tk.Button(control_frame, text="<< 前へ", command=self.show_prev_image)
        self.prev_button.pack(side="left", padx=10)
        self.info_label = tk.Label(control_frame, text="")
        self.info_label.pack(side="left", expand=True)

        self.next_button = tk.Button(control_frame, text="次へ >>", command=self.show_next_image)
        self.next_button.pack(side="right", padx=10)
        self.load_image(self.current_image_index)
        
        # Bind arrow keys
        self.bind("<Left>", lambda e: self.show_prev_image())
        self.bind("<Right>", lambda e: self.show_next_image())

    def load_image(self, index):
        if not (0 <= index < len(self.image_files)):
            return

        self.current_image_index = index
        filepath = self.image_files[index]

        try:
            # Open image and resize it to fit the window while maintaining aspect ratio
            image = Image.open(filepath)
            
            # Temporarily set canvas size to get correct dimensions
            self.update()
            canvas_width = self.main_canvas.winfo_width()
            canvas_height = self.main_canvas.winfo_height()

            img_width, img_height = image.size
            
            # Calculate aspect ratios
            w_ratio = canvas_width / img_width
            h_ratio = canvas_height / img_height
            ratio = min(w_ratio, h_ratio)
            
            new_width = int(img_width * ratio)
            new_height = int(img_height * ratio)

            resized_image = image.resize((new_width, new_height), Image.Resampling.LANCZOS)
            self.photo_image = ImageTk.PhotoImage(resized_image)
            # Clear canvas and display new image
            self.main_canvas.delete("all")
            self.main_canvas.create_image(canvas_width // 2, canvas_height // 2, anchor="center", image=self.photo_image)
            # Update info label
            self.info_label.config(text=f"{filepath.name} ({self.current_image_index + 1} / {len(self.image_files)})")

        except Exception as e:
            self.main_canvas.delete("all")
            self.main_canvas.create_text(self.main_canvas.winfo_width() // 2, self.main_canvas.winfo_height() // 2, 
                                         text=f"画像を開けませんでした:\n{filepath.name}\n{e}", fill="white", anchor="center")
            self.info_label.config(text=f"{filepath.name} (読み込みエラー)")

        # Update button states
        self.prev_button.config(state="normal" if self.current_image_index > 0 else "disabled")
        self.next_button.config(state="normal" if self.current_image_index < len(self.image_files) - 1 else "disabled")

    def show_prev_image(self):
        self.load_image(self.current_image_index - 1)

    def show_next_image(self):
        self.load_image(self.current_image_index + 1)