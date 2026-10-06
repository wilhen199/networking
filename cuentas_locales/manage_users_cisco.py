import concurrent.futures as cf
import os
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

# Read file data xlsx using pandas
df = pd.read_excel("./Files/cuentas_locales.xlsx", "Hoja1")

# Save DataFrame into excel file
output_file = "./Results/cuentas_locales_results.xlsx"

# Common data to connect to the device
# device_params = dev.cisco_ssh
device_params = dev.cisco_telnet

# List to storage results
results = []
results_lock = threading.Lock()


def verify_device(row):
    ip_address = row["ip_address"]
    expected_hostname = row.get("expected_hostname")

    # Update device parameters with the IP address
    device_params_local = device_params.copy()
    device_params_local["host"] = ip_address

    # Save ssh logs
    output_logs = f"./session_logs/{ip_address}.log"
    device_params_local["session_log"] = output_logs

    pprint(f"Connecting to {ip_address}...")
    try:
        with ConnectHandler(**device_params_local) as net_connect:
            # Enable the device to execute commands
            net_connect.enable()
            current_prompt = net_connect.find_prompt()

            output = str(
                net_connect.send_command(
                    "show running-config | include username",
                    expect_string=current_prompt,
                    read_timeout=180,
                )
            )
            pprint(f"Users on {ip_address} {expected_hostname}: {output}")

            # Find all users and verify only allowed ones are present
            existing_users = []
            for line in output.splitlines():
                if line.startswith("username"):
                    user = line.split()[1]
                    existing_users.append(user)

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
                # Generate delete commands for users not in the allowed list
                delete_commands = [
                    f"no username {user}"
                    for user in existing_users
                    if user not in allowed_users
                ]
                pprint(f"Commands to execute on {ip_address}: {delete_commands}")

                # Enter global configuration mode
                net_connect.config_mode()

                for cmd in delete_commands:
                    pprint(f"Deleting user on {ip_address} {expected_hostname} : {cmd}")
                    net_connect.send_command_timing(
                        cmd, strip_prompt=False, strip_command=False
                    )
                    net_connect.send_command_timing(
                        "\n", strip_prompt=False, strip_command=False
                    )  # Confirm deletion

                # Add allowed users if not already present
                missing_users = allowed_users - set(existing_users)
                new_user_commands = [
                    f'username {user} privilege 15 secret {os.getenv(f"pass_{user}")}'
                    for user in missing_users
                ]
                if new_user_commands:
                    pprint(
                        f"Adding users on {ip_address} {expected_hostname}: {new_user_commands}"
                    )
                    net_connect.send_config_set(new_user_commands)
                    net_connect.save_config()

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
