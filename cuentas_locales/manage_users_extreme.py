import concurrent.futures as cf
import os
import re
import threading

import devices as dev
import pandas as pd
from dotenv import load_dotenv
from netmiko import (
    ConnectHandler,
    NetMikoAuthenticationException,
    NetMikoTimeoutException,
)
from paramiko.ssh_exception import SSHException
from rich.pretty import pprint

load_dotenv()

# Read data from the xlsx file using pandas
df = pd.read_excel("./Files/extreme.xlsx", "Hoja1")

# Save the DataFrame to an Excel file
output_file = "./Results/extreme_results.xlsx"

# Common connection parameters (SSH or Telnet)
# device_params = dev.extreme_ssh
device_params = dev.extreme_telnet


# List to store results
results = []
results_lock = threading.Lock()


def verify_device(row):
    ip_address = row["ip_address"]
    expected_hostname = row.get("expected_hostname")

    # Update device parameters with the current IP
    device_params_local = device_params.copy()
    device_params_local["host"] = ip_address

    # Save SSH logs
    output_logs = f"./session_logs/{ip_address}.log"
    device_params_local["session_log"] = output_logs

    pprint(f"Connecting to {ip_address}...")
    try:
        with ConnectHandler(**device_params_local) as net_connect:
            # Get device prompt
            current_prompt = net_connect.find_prompt()

            # Get current device configuration
            output = str(
                net_connect.send_command(
                    "show accounts", expect_string=current_prompt, read_timeout=180
                )
            )

            # Extract usernames using a regular expression
            usernames = re.findall(r"^\s+([a-zA-Z0-9]+)", output, re.MULTILINE)
            existing_users = usernames[1:]

            # Print the user list
            pprint(f"Users on {ip_address} {expected_hostname}: {existing_users}")

            allowed_users = {
                u
                for u in {os.getenv("user_campus"), os.getenv("user_ntt")}
                if u is not None
            }

            if (
                set(existing_users) == allowed_users
            ):  # Remove duplicates in existing_users list and compare with allowed users
                pprint(
                    f"On {ip_address} {expected_hostname}, only allowed users are configured: {', '.join(existing_users)}"
                )
                result = f"{ip_address},{expected_hostname},{current_prompt},Allowed users already configured"
            else:
                delete_commands = [
                    f"delete account {user}"
                    for user in existing_users
                    if user not in allowed_users
                ]
                pprint(f"Commands to execute on {ip_address}: {delete_commands}")

                # Send delete commands
                for cmd in delete_commands:
                    pprint(f"Deleting user on {ip_address}: {cmd}")
                    net_connect.send_command_timing(
                        cmd, strip_prompt=False, strip_command=False
                    )
                    net_connect.send_command_timing(
                        "\n", strip_prompt=False, strip_command=False
                    )  # Confirm deletion

                # Add allowed users if not already present
                missing_users = allowed_users - set(existing_users)
                new_users = [
                    f'create account admin {user} {os.getenv(f"pass_{user}")}'
                    for user in missing_users
                ]

                if new_users:
                    pprint(
                        f"Adding users on {ip_address} {expected_hostname}: {new_users}"
                    )
                    net_connect.send_config_set(new_users)

                # Commands to save configuration
                net_connect.send_command_timing(
                    "save configuration", strip_prompt=False, strip_command=False
                )
                current_prompt = net_connect.find_prompt()
                missing_users_str = ", ".join(missing_users) if missing_users else "0"
                result = f"{ip_address},{expected_hostname},{current_prompt},Users updated: removed non-allowed and added missing {missing_users_str}"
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

# # Headers for saving results to an xlsx file:
header = ["ip_address", "expected_hostname", "prompt", "result"]

data = []
for result in results:
    fields = result.split(",", 3)
    data.append(fields)

# Create a DataFrame with the results
df = pd.DataFrame(data, columns=header)

# Save the DataFrame to an Excel file
df.to_excel(output_file, index=False)
pprint(f"Results saved in {output_file}")
