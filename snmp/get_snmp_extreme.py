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
df = pd.read_excel("./Files/snmp_extreme_2_wf.xlsx")

# Save the DataFrame to an Excel file
output_file = "./Results/snmp_extreme_ss_results.xlsx"


# Common connection parameters (SSH or Telnet)
device_params = dev.extreme_ssh
# device_params = dev.extreme_telnet

# List to store results
results = []
results_lock = threading.Lock()


def verify_device(row):
    ip_address = row["ip_address"]
    expected_hostname = row.get(
        "expected_hostname"
    )  # Get expected hostname if available

    # Update device parameters with the current IP
    device_params_local = device_params.copy()
    device_params_local["host"] = ip_address

    # Save SSH logs
    output_logs = f"./session_logs/session_log_{ip_address}.log"
    device_params_local["session_log"] = output_logs

    pprint(f"Connecting to {ip_address}...")
    try:
        with ConnectHandler(**device_params_local) as net_connect:
            # Enter enable mode
            net_connect.enable()
            Heartbeat = net_connect.is_alive()
            prompt = net_connect.find_prompt()
            output_snmp = net_connect.send_command(
                "sh configuration | i community", read_timeout=180
            )
            # Compare isalive result
            if Heartbeat:
                result = (
                    f"{ip_address},{expected_hostname},alive,{prompt},{output_snmp}"
                )
                print(result)
            else:
                result = f"{ip_address},{expected_hostname},not alive,,"
                print(result)

    except NetMikoTimeoutException:
        print(f"Timeout connecting to {ip_address}")
        result = f"{ip_address},{expected_hostname},,,Error: Timeout"
    except NetMikoAuthenticationException:
        print(f"Authentication failed connecting to {ip_address}")
        result = f"{ip_address},{expected_hostname},,,Error: Authentication failed"
    except SSHException:
        print(f"SSH might not be enabled: {ip_address}")
        result = f"{ip_address},{expected_hostname},,,Error: SSH connection failed"
    except (OSError, ValueError, RuntimeError) as err:
        print(f"Error connecting to {ip_address}: {err}")
        result = f"{ip_address},{expected_hostname},,,Error: General {err}"
    with results_lock:
        results.append(result)


# Create a ThreadPoolExecutor to manage threads
with cf.ThreadPoolExecutor() as executor:
    futures = [executor.submit(verify_device, row) for index, row in df.iterrows()]

    # Ensure all threads have completed
    for future in cf.as_completed(futures):
        future.result()

# Headers for saving results to an xlsx file:
header = ["ip_address", "expected_hostname", "alive?", "prompt", "SNMP"]


data = []
for result in results:
    fields = result.split(",", 4)
    data.append(fields)

# Create a DataFrame with the results
df = pd.DataFrame(data, columns=header)


# Function to remove non-allowed characters
def clean_string(s):
    if isinstance(s, str):
        # Replace non-allowed characters with an empty string
        return re.sub(r"[\x00-\x1F\x7F]", "", s)
    return s


# Apply the function to the entire DataFrame
df_clean = df.map(clean_string)

# Write the clean DataFrame to Excel
df_clean.to_excel(output_file, index=False)
pprint(f"Results saved in {output_file}")
