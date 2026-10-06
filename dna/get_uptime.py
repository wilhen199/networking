import concurrent.futures as cf
import re
import threading
import time

import devices as dev
import pandas as pd
from netmiko import (
    ConnectHandler,
    NetMikoAuthenticationException,
    NetMikoTimeoutException,
)
from paramiko.ssh_exception import SSHException
from rich.pretty import pprint

# Start execution timer
start_time = time.time()

# Read data from the xlsx file using pandas
df = pd.read_excel("./Files/uptime.xlsx", "Hoja1")

# Save the DataFrame to an Excel file
output_file = "./Results/uptime_results.xlsx"

# Common connection parameters for netmiko (adjust as needed)
device_params = dev.cisco_ssh
# device_params = dev.cisco_telnet

# List to store results
results = []
results_lock = threading.Lock()


def verify_device(row):
    ip_address = row["ip_address"]
    expected_hostname = row.get(
        "expected_hostname"
    )  # Get expected hostname if available
    result = f"{ip_address},{expected_hostname},,Error: Unexpected output"  # Initialize result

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
            current_prompt = net_connect.find_prompt()

            result_script = "OK"
            # Get current device configuration
            device_info = str(
                net_connect.send_command(
                    "show version", expect_string=current_prompt, read_timeout=180
                )
            )
            match_model = re.search(r"Model [N-n]umber+(\W)+(.*)", device_info)
            model = match_model.group(2) if match_model else "N/A"
            serial = re.findall(
                r"System [S-s]erial [N-n]umber\s+:\s+(\S+)", device_info
            )

            match_software = re.search(r"(Version)+(.*)", device_info)
            software = match_software.group() if match_software else "N/A"

            match_uptime = re.search(r"uptime+(.*)", device_info)
            uptime = match_uptime.group() if match_uptime else "N/A"

            result = f"{ip_address};{expected_hostname};{result_script};{current_prompt};{uptime};{model};{serial};{software}"
    except NetMikoTimeoutException:
        print(f"Timeout connecting to {ip_address}")
        result = f"{ip_address};{expected_hostname};Error: Timeout;;;;;"
    except NetMikoAuthenticationException:
        print(f"Authentication failed connecting to {ip_address}")
        result = f"{ip_address};{expected_hostname};Error: Authentication failed;;;;;"
    except SSHException:
        print(f"SSH might not be enabled: {ip_address}")
        result = f"{ip_address};{expected_hostname};Error: SSH connection failed;;;;;"
    except (OSError, ValueError, RuntimeError) as err:
        print(f"Error connecting to {ip_address}: {err}")
        result = f"{ip_address};{expected_hostname};Error: General {err};;;;;"
    with results_lock:
        results.append(result)


# Create a ThreadPoolExecutor to manage threads
with cf.ThreadPoolExecutor() as executor:
    futures = [executor.submit(verify_device, row) for index, row in df.iterrows()]

    # Ensure all threads have completed
    for future in cf.as_completed(futures):
        future.result()

# Headers for saving results to an xlsx file:
header = [
    "ip_address",
    "expected_hostname",
    "result_script",
    "prompt",
    "uptime",
    "modelo",
    "serial",
    "software",
]  # Define the file header

data = []
for result in results:
    fields = result.split(";", 7)
    data.append(fields)

# Create a DataFrame with the results
df = pd.DataFrame(data, columns=header)

# Save the DataFrame to an Excel file
df.to_excel(output_file, index=False)
pprint(f"Results saved in {output_file}")

# Calculate and display total execution time
end_time = time.time()
elapsed_time = (end_time - start_time) / 60
pprint(f"Total execution time: {elapsed_time:.2f} minutes")
