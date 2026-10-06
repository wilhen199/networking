import concurrent.futures as cf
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
df = pd.read_excel("./Files/netconf.xlsx", "Hoja1")

# Save the DataFrame to an Excel file
output_file = "./Results/netconf_results.xlsx"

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

    # Update device parameters with the current IP
    device_params_local = device_params.copy()
    device_params_local["host"] = ip_address

    # Save SSH logs
    output_logs = f"./session_logs/{ip_address}.log"
    device_params_local["session_log"] = output_logs

    pprint(f"Connecting to {ip_address}...")
    try:
        with ConnectHandler(**device_params_local) as net_connect:
            # Enter enable mode
            net_connect.enable()
            current_prompt = net_connect.find_prompt()

            # Get current device configuration
            netconf_status = net_connect.send_command(
                "show running-config | include netconf",
                expect_string=current_prompt,
                read_timeout=180,
            )
            pprint(f"{expected_hostname} status: {netconf_status}")
            if netconf_status == "netconf-yang":
                result = f"{ip_address},{expected_hostname},{current_prompt},netconf-yang configured"
                print(result)
            else:
                net_connect.config_mode()
                net_connect.send_command_timing(
                    "netconf-yang", strip_prompt=False, strip_command=False
                )
                net_connect.send_command_timing(
                    "do wr", strip_prompt=False, strip_command=False
                )
                result = f"{ip_address},{expected_hostname},{current_prompt},netconf-yang updated"
                print(result)

    except NetMikoTimeoutException:
        print(f"Timeout connecting to {ip_address}")
        result = f"{ip_address},{expected_hostname},,Error: Timeout"
    except NetMikoAuthenticationException:
        print(f"Authentication failed connecting to {ip_address}")
        result = f"{ip_address},{expected_hostname},,Error: Authentication failed"
    except SSHException:
        print(f"SSH might not be enabled: {ip_address}")
        result = f"{ip_address},{expected_hostname},,Error: SSH connection failed"
    except (OSError, ValueError, RuntimeError) as err:
        print(f"Error connecting to {ip_address}: {err}")
        result = f"{ip_address},{expected_hostname},,Error: General {err}"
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
    "prompt",
    "result",
]  # Define the file header

data = []
for result in results:
    fields = result.split(",", 3)
    data.append(fields)

# Create a DataFrame with the results
df = pd.DataFrame(data, columns=header)

# Save the DataFrame to an Excel file
df.to_excel(output_file, index=False)
pprint(f"Results saved in {output_file}")
