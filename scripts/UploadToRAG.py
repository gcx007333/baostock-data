import requests
import os
import glob

# 配置
API_KEY = "brx-155KRPT-0HFM7R8-QJQ727W-CP15RGG"
WORKSPACE = "Trading Project"  # 你的工作区名称
BASE_URL = "http://localhost:3001/api"  # 基础URL

headers = {
    "Authorization": f"Bearer {API_KEY}",
    "accept": "application/json"
}

# 使用原始字符串避免转义问题
project_path = r"D:\projects\Baostock-data"

# 检查目录是否存在
if not os.path.exists(project_path):
    print(f"❌ 目录不存在：{project_path}")
    exit(1)

print(f"📁 扫描目录：{project_path}")

# 收集所有要上传的文件
files_to_upload = []

# 添加所有Python文件
py_files = glob.glob(os.path.join(project_path, "**/*.py"), recursive=True)
files_to_upload.extend(py_files)
print(f"找到 {len(py_files)} 个Python文件")

# 添加README.md（如果在根目录）
readme_path = os.path.join(project_path, "README.md")
if os.path.exists(readme_path):
    files_to_upload.append(readme_path)
    print("找到 README.md")

if not files_to_upload:
    print("❌ 没有找到任何文件")
    exit(1)

# 逐个上传文件
print(f"\n开始上传 {len(files_to_upload)} 个文件...")

# 用于记录上传结果
success_count = 0
fail_count = 0

for file_path in files_to_upload:
    # 获取相对于项目根目录的路径（保持目录结构）
    rel_path = os.path.relpath(file_path, project_path)
    
    try:
        # 打开文件并上传
        with open(file_path, 'rb') as f:
            files = {
                'file': (rel_path, f, 'application/octet-stream')
            }
            
            # 正确的API端点 - /workspace/{WORKSPACE}/upload
            url = f"{BASE_URL}/workspace/{WORKSPACE}/upload"
            
            print(f"正在上传：{rel_path}...", end='', flush=True)
            
            response = requests.post(
                url,
                headers=headers,
                files=files
            )
            
            if response.status_code == 200:
                result = response.json()
                if result.get('success'):
                    print(f" ✅ 成功")
                    success_count += 1
                else:
                    print(f" ❌ 失败: {result.get('error', '未知错误')}")
                    fail_count += 1
            else:
                print(f" ❌ 失败 (状态码: {response.status_code})")
                print(f"   响应: {response.text}")
                fail_count += 1
                
    except Exception as e:
        print(f" ❌ 上传出错: {e}")
        fail_count += 1

print(f"\n🎉 上传完成！成功：{success_count} 个，失败：{fail_count} 个")
print("\n现在请返回AnythingLLM界面：")
print("1. 进入 'Trading Project' 工作区")
print("2. 点击右上角的 '保存并嵌入' (Save and Embed) 按钮")
print("3. 等待向量化完成")
print("4. 开始测试问答效果！")