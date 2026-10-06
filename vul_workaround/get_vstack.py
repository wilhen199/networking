import concurrent.futures as cf
import re
import threading

import devices as dev
import pandas as pd
from netmiko import (
    ConnectHandler,
    NetMikoAuthenticationException,
    NetMikoTimeoutException,
)
from paramiko.ssh_exception import SSHException
from rich.pretty import pprint

# Read data from the xlsx file using pandas
df = pd.read_excel("./Files/vstack.xlsx", "Hoja1")

# Output Excel file path
output_file = "./Results/set_no_vstack_results.xlsx"

# Common connection parameters for netmiko (adjust as needed)
device_params = dev.cisco_ssh
# device_params = dev.cisco_telnet

# List to store multiple results per device
results = []
results_lock = threading.Lock()


def verify_device(row):
    ip_address = row["ip_address"]
    expected_hostname = row.get(
        "expected_hostname"
    )  # Get expected hostname if available
    result = f"{ip_address},{expected_hostname},,Error: Unexpected output"

    device_params_local = device_params.copy()
    device_params_local["host"] = ip_address

    output_logs = f"./session_logs/session_log_{ip_address}.log"
    device_params_local["session_log"] = output_logs

    pprint(f"Connecting to {ip_address}...")
    try:
        with ConnectHandler(**device_params_local) as net_connect:

            net_connect.enable()
            current_prompt = net_connect.find_prompt()

            # Get current device configuration
            output = str(
                net_connect.send_command(
                    "show vstack config", expect_string=current_prompt, read_timeout=180
                )
            )
            match = re.search(r"Role:\s+(.*)", output)
            vstack = match.group(1).strip() if match else None
            print(vstack)

            result = f"{ip_address},{expected_hostname},{current_prompt},{vstack}"

    except NetMikoTimeoutException:
        print(f"Timeout trying to connect to {ip_address}")
        result = f"{ip_address},{expected_hostname},,Error: Timeout"
    except NetMikoAuthenticationException:
        print(f"Authentication failed trying to connect to  {ip_address}")
        result = f"{ip_address},{expected_hostname},,Error: Authentication failed"
    except SSHException:
        print(f"SSH might not be enabled: {ip_address}")
        result = f"{ip_address},{expected_hostname},,Error: SSH connection failed"
    except (OSError, ValueError, RuntimeError) as err:
        print(f"Error trying to connect to {ip_address}: {err}")
        result = f"{ip_address},{expected_hostname},,Error: General {err}"
    with results_lock:
        results.append(result)


# Create a ThreadPoolExecutor to manage threads
with cf.ThreadPoolExecutor() as executor:
    futures = [executor.submit(verify_device, row) for index, row in df.iterrows()]

    # Ensure all threads have completed
    for future in cf.as_completed(futures):
        future.result()


header = [
    "ip_address",
    "expected_hostname",
    "prompt",
    "result",
]

data = []
for result in results:
    fields = result.split(",", 3)
    data.append(fields)

# Create a DataFrame with the results
df = pd.DataFrame(data, columns=header)

# Save DataFrame
df.to_excel(output_file, index=False)
pprint(f"Results saved in {output_file}")
