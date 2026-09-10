import ast
import tempfile
import tkinter as tk
import unittest
from pathlib import Path
from tkinter import ttk
from unittest.mock import Mock

from app.ui.components import ScrollableFrame, DetailsDialog
from app.ui.file_dialogs import FilePicker
from app.ui.scrolling import bind_scroll
from app.ui.theme import configure_osyn_theme
from app.ui.tools_dialogs import confirm_restore


class SourceAuditTests(unittest.TestCase):
    def test_no_ui_module_constructs_scrollbars_or_uses_native_file_pickers(self):
        for path in Path("app/ui").rglob("*.py"):
            tree=ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if isinstance(node,ast.Call) and isinstance(node.func,ast.Attribute):
                    self.assertNotEqual(node.func.attr,"Scrollbar",str(path))
                if isinstance(node,ast.ImportFrom) and node.module=="tkinter":
                    self.assertNotIn("filedialog",[name.name for name in node.names],str(path))


class TouchScrollTests(unittest.TestCase):
    def test_fullscreen_dialog_owns_its_position_and_has_no_window_chrome(self):
        from app.ui.virtual_keyboard import _fit_dialog
        self.root.attributes("-fullscreen",True)
        dialog=tk.Toplevel(self.root)
        _fit_dialog(dialog,940,570)
        self.root.update()
        self.assertTrue(dialog.overrideredirect())
        self.assertGreaterEqual(dialog.winfo_rooty(),0)
        self.assertLessEqual(dialog.winfo_rooty()+dialog.winfo_height(),dialog.winfo_screenheight())
        dialog.destroy()

    def setUp(self):
        try:self.root=tk.Tk(className="OSYNAppliance")
        except tk.TclError:self.skipTest("affichage absent")
        self.root.geometry("1024x600")
        self.errors=[]
        self.root.report_callback_exception=lambda *args:self.errors.append(str(args[1]))
        configure_osyn_theme(self.root)

    def tearDown(self):
        if hasattr(self,"root"):
            self.root.update_idletasks()
            self.root.destroy()
            self.assertEqual(self.errors,[])

    def assert_no_bars(self, widget):
        for child in widget.winfo_children():
            self.assertNotIn("scrollbar",child.winfo_class().lower())
            self.assert_no_bars(child)

    def test_long_canvas_remains_reachable_by_wheel_and_drag_without_gutter(self):
        frame=ScrollableFrame(self.root);frame.pack(fill="both",expand=True)
        called=Mock()
        for n in range(50):
            ttk.Button(frame.content,text=f"Ligne {n}",command=called).pack(fill="x",pady=3)
        frame.refresh_input_bindings();self.root.update()
        self.assertEqual(frame.canvas.winfo_width(),frame.winfo_width())
        self.assert_no_bars(frame)
        first=frame.content.winfo_children()[0]
        first.event_generate("<MouseWheel>",delta=-120);self.root.update()
        self.assertGreater(frame.canvas.yview()[0],0)
        frame.canvas.yview_moveto(0);self.root.update()
        first.event_generate("<ButtonPress-1>",x=30,y=20,rooty=300)
        first.event_generate("<B1-Motion>",x=30,y=0,rooty=120)
        first.event_generate("<ButtonRelease-1>",x=30,y=0,rooty=120)
        self.root.update();called.assert_not_called()
        self.assertGreater(frame.canvas.yview()[0],0)
        frame.canvas.yview_moveto(1);self.root.update()
        self.assertAlmostEqual(frame.canvas.yview()[1],1,places=2)

    def test_text_wheel_and_shift_selection_preserve_copyable_content(self):
        text=tk.Text(self.root,wrap="word");text.pack(fill="both",expand=True)
        text.insert("1.0","\n".join(f"ligne {n}" for n in range(300)))
        text.configure(state="disabled");bind_scroll(text);self.root.update()
        text.event_generate("<Button-5>");self.root.update()
        self.assertGreater(text.yview()[0],0)
        text.tag_add("sel","1.0","1.end")
        self.assertEqual(text.get("sel.first","sel.last"),"ligne 0")
        self.assert_no_bars(text)

    def test_file_picker_pages_and_details_never_create_bars(self):
        with tempfile.TemporaryDirectory() as folder:
            for n in range(15):Path(folder,f"fixture-{n:02}.txt").write_text("fixture")
            picker=FilePicker(self.root,initialdir=folder)
            # Run the same asynchronous callback cycle as the appliance.
            def check():
                if picker.pending is not None:
                    self.root.after(30,check);return
                self.assertEqual(len(picker.body.winfo_children()),6)
                picker.page(1);self.assertEqual(picker.offset,6)
                self.assert_no_bars(picker.dialog)
                picker.close()
            self.root.after(60,check)
            timeout=self.root.after(3000,lambda: picker.close() if not picker.closed else None)
            picker.dialog.wait_window()
            self.root.after_cancel(timeout)
        def close_details():
            for child in self.root.winfo_children():
                if isinstance(child,tk.Toplevel):
                    self.assert_no_bars(child);child.destroy()
        self.root.after(80,close_details)
        DetailsDialog.show(self.root,"Détails","fixture",(("Long",tuple((str(n),"A"*80) for n in range(100))),))

    def test_restore_dialog_cancel_does_not_grant_confirmation(self):
        plan={"source":"fixture","target":{"protocol":"MIFARE","uid":"fixture"},"compatibility":"fixture",
              "verification":"read-back","preserved":["block0"],"changes":[{"address":1,"before":"11"*16,"after":"22"*16}],"unchanged":0,"skipped":[]}
        def close():
            for child in self.root.winfo_children():
                if isinstance(child,tk.Toplevel):
                    self.assert_no_bars(child);child.destroy()
        self.root.after(80,close)
        self.assertFalse(confirm_restore(self.root,plan))


if __name__=="__main__":unittest.main()
