"""Local Team Project sign-in. No credentials go through MCP or command arguments."""
import os
from pathlib import Path
import queue
import threading
import tkinter as tk
from tkinter import ttk
from urllib.parse import urlparse


def sign_in(api, identity, username, password, paired=False):
    from device_store import save_device
    import requests
    url = urlparse(api)
    if url.scheme != 'https' and not (url.scheme == 'http' and url.hostname in ('127.0.0.1','localhost','::1')):
        return False, '远程服务须使用 HTTPS。'
    try:
        with requests.Session() as client:
            client.trust_env = False
            endpoint = '/auth/devices/pair' if paired else '/auth/login'
            payload = dict(code=password.strip()) if paired else dict(username=username.strip(),password=password,label='Team Project / DeepSeek Harness')
            res = client.post(api.rstrip('/')+endpoint,json=payload,timeout=15,allow_redirects=False)
        if paired and res.status_code == 401:
            return False, '配对码无效、已用或已过期，请重新生成。'
        if paired and res.status_code == 404:
            return False, '此平台尚未启用配对，请更新后端。'
        if res.status_code == 401:
            return False, '账号或密码不正确，请重新输入。'
        if res.status_code == 429:
            return False, '登录次数过多，请稍后再试。'
        if res.status_code != 200:
            return False, f'登录失败（HTTP {res.status_code}）。'
        data = res.json()
        if not isinstance(data, dict) or not data.get('token'):
            return False, '平台没有返回有效登录信息。'
        name = data.get('username') or username.strip()
        data['username'] = name
        save_device(identity, api, data, paired)
        return True, name
    except requests.RequestException:
        return False, '无法连接平台，请确认服务已启动。'
    except (OSError, ValueError):
        return False, '无法保存登录状态，请检查本机配置。'


def show(api, identity, after_login=None):
    win = tk.Tk()
    win.title('Team Project · 账号登录')
    win.resizable(False, False)
    win.configure(bg='#f6f8fb')
    win.option_add('*Font', ('Microsoft YaHei UI', 10))
    frame = tk.Frame(win, bg='#f6f8fb', padx=32, pady=24)
    frame.pack()
    def label(text, **kwargs):
        obj = tk.Label(frame, text=text, bg='#f6f8fb', anchor='w', **kwargs)
        obj.pack(fill='x')
        return obj
    label('Team Project', font=('Segoe UI', 19, 'bold'), fg='#163149')
    title = '团队知识平台'
    label(title+'  ·  '+api, fg='#52677c', pady=8)
    method = ttk.Combobox(frame,values=['账号密码','平台配对码'],state='readonly')
    method.current(0)
    method.pack(fill='x',pady=6)
    account_label = label('账号', pady=5)
    name = ttk.Entry(frame, width=40)
    name.pack(fill='x', ipady=5)
    secret_label = label('密码', pady=5)
    pwd = ttk.Entry(frame, show='●')
    pwd.pack(fill='x', ipady=5)
    status = label('登录后自动保持登录状态，本机不保存密码。', fg='#52677c', pady=12)
    messages = queue.Queue()
    def worker(user, secret, paired):
        try:
            ok, text = sign_in(api, identity, user, secret, paired)
            if ok and after_login:
                after_login()
            messages.put((ok, text))
        except Exception:
            messages.put((False, '登录设置未完成，请检查平台或插件配置。'))
    def poll():
        if messages.empty():
            win.after(100, poll)
            return
        ok, value = messages.get()
        button.configure(state='normal')
        if ok:
            status.configure(text='登录成功 · '+value, fg='#067664')
            name.configure(state='disabled')
            pwd.configure(state='disabled')
            button.configure(text='完成，重启 Harness 后进入练习' if after_login else '完成，返回 Harness 继续', command=win.destroy)
            win.bind('<Return>', lambda e: win.destroy())
        else:
            method.configure(state='readonly')
            status.configure(text=value, fg='#b33131')
            pwd.focus_set()
    def submit(*_):
        if button['state']=='disabled':
            return
        user, secret = name.get().strip(), pwd.get()
        paired = method.current()==1
        if not secret.strip() or (not paired and not user):
            status.configure(text='请粘贴平台配对码。' if paired else '请填写账号和密码。', fg='#b33131')
            return
        pwd.delete(0, 'end')
        status.configure(text='正在登录…', fg='#52677c')
        method.configure(state='disabled')
        button.configure(state='disabled')
        threading.Thread(target=worker, args=(user, secret, paired), daemon=True).start()
        win.after(100,poll)
    button = tk.Button(frame, text='登  录', command=submit, bg='#07695e', fg='white',
                       relief='flat', cursor='hand2', pady=7)
    button.pack(fill='x')
    def toggle(*_):
        paired=method.current()==1
        pwd.delete(0,'end')
        if paired:
            account_label.pack_forget()
            name.pack_forget()
        else:
            account_label.pack(before=secret_label,fill='x')
            name.pack(before=secret_label,fill='x',ipady=5)
        secret_label.configure(text='一次性配对码' if paired else '密码')
        status.configure(text='在平台「项目设置」中生成配对码。' if paired else '登录后自动保持登录状态，本机不保存密码。',fg='#52677c')
        button.configure(text='绑定设备' if paired else '登录')
        (pwd if paired else name).focus_set()
    method.bind('<<ComboboxSelected>>',toggle)
    toggle()
    win.bind('<Return>',submit)
    win.update_idletasks()
    win.geometry('+%d+%d'%((win.winfo_screenwidth()-win.winfo_width())//2,
                           (win.winfo_screenheight()-win.winfo_height())//2))
    win.lift()
    name.focus_force()
    win.mainloop()


if __name__=='__main__':
    show(os.environ.get('SUPERCODER_API','http://127.0.0.1:8030'),
         Path(os.environ.get('TEAM_PROJECT_IDENTITY_FILE',Path.home()/'.dsh/supercoder-team-identity.json')).expanduser())
