import subprocess

result = subprocess.run(["spotdl", "--version"], capture_output=True, text=True)
print("stdout:", result.stdout)
print("stderr:", result.stderr)
print("return code:", result.returncode)
