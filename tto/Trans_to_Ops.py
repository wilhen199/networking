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
df = pd.read_excel("./Files/TTO.xlsx", "Hoja1")

# Save the DataFrame to an Excel file
output_file = "./Results/TTO_results.xlsx"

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
    jira = row["jira"]  # Get jira project id
    project_description = row["project_description"]  # Get project description
    network = "N/A"
    network_status = "N/A"
    dna = "N/A"
    dna_status = "N/A"

    # Update device parameters with the current IP
    device_params_local = device_params.copy()
    device_params_local["host"] = ip_address

    # Save SSH logs
    output_logs = f"./session_logs/{ip_address}.log"
    device_params_local["session_log"] = output_logs

    # Initialize result as an empty dict before attempting any operation
    result = {
        "ip_address": ip_address,
        "expected_hostname": expected_hostname,
        "jira": jira,
        "project_description": project_description,
        "result_script": "OK",
        "modelo": "N/A",
        "serial": "N/A",
        "software": "N/A",
        "time": "N/A",
        "users": [],
        "loopback": "N/A",
        "interface_mpls": [],
        "int_description": [],
        "tacacs_source": "",
        "snmp_community": "N/A",
        "netconf_status": "N/A",
        "license_network": "N/A",
        "license_dna": "N/A",
        "VLANs": [],
    }

    pprint(f"Connecting to {ip_address}...")
    try:
        with ConnectHandler(**device_params_local) as net_connect:
            # Enter enable mode
            net_connect.enable()
            current_prompt = net_connect.find_prompt()

            # Get device information
            device_info = net_connect.send_command(
                "show version", expect_string=current_prompt, read_timeout=180
            )

            # Get active VLANs
            vlan_brief = net_connect.send_command(
                "show vlan brief | include active",
                expect_string=current_prompt,
                read_timeout=180,
            )
            vlans = []

            # Get model, serial and OS of the device, VLANs
            if "Cisco Nexus" in device_info:  # If device is Cisco Nexus, run this block
                modelo = re.search(
                    r"Hardware\s+(.*)", device_info, re.IGNORECASE
                ).group(1)
                serial = re.search(
                    r"VDH=+(.*)",
                    net_connect.send_command(
                        "show license host-id",
                        expect_string=current_prompt,
                        read_timeout=180,
                    ),
                ).group(1)
                software = re.search(r"System version+(.*)", device_info).group()
                for line in vlan_brief.splitlines():
                    if line.strip() and any(
                        keyword in line for keyword in ["Ports", "active", "----"]
                    ):
                        vlan_data = line.split()
                        if (
                            len(vlan_data) >= 2
                        ):  # Verifica que haya al menos dos elementos (ID y nombre)
                            vlan_id = vlan_data[0]
                            vlan_name = vlan_data[1]
                            vlans.append([vlan_id, vlan_name])
            else:  # Otherwise, run this block
                modelo = re.search(r"Model [N-n]umber+(\W)+(.*)", device_info).group(2)
                serial = re.findall(
                    r"System [S-s]erial [N-n]umber\s+:\s+(\S+)", device_info
                )
                software = re.search(r"(Version)+(.*)", device_info).group()
                for line in vlan_brief.splitlines():
                    if line.strip() and not line.startswith("VLAN"):
                        vlan_data = line.split()
                        vlan_id = vlan_data[0]
                        vlan_name = vlan_data[1]
                        vlans.append([vlan_id, vlan_name])
            vlans_active = pd.DataFrame(vlans, columns=["ID", "NAME"]).to_string(
                index=False
            )

            # Get local users
            usernames = net_connect.send_command(
                "show running-config | include username",
                expect_string=current_prompt,
                read_timeout=180,
            )
            existing_users = []
            for line in usernames.splitlines():
                if line.startswith("username"):
                    user = line.split()[1]
                    existing_users.append(user)

            # Get SNMP Community
            snmp = net_connect.send_command(
                "show running-config | include community",
                expect_string=current_prompt,
                read_timeout=180,
            )

            # Get device license
            if (
                "Cisco IOS XE" in device_info or "license" in device_info.lower()
            ):  # If device is Cisco XE or 'license' appears in show version, run this block
                license = net_connect.send_command(
                    "show license usage", expect_string=current_prompt, read_timeout=180
                ).splitlines()
                if len(license) > 18:
                    network = re.search(
                        r"Network[-\s]+(.*)", license[4], re.IGNORECASE
                    ).group(0)
                    network_status = re.search(
                        r"Status+(.*)", license[7], re.IGNORECASE
                    ).group(0)
                    dna = re.search(r"dna[-\s]+(.*)", license[15], re.IGNORECASE).group(
                        0
                    )
                    dna_status = re.search(
                        r"Status+(.*)", license[18], re.IGNORECASE
                    ).group(0)
                else:
                    print(f"Insufficient output for {ip_address}")
            else:  # Otherwise, if 'license' is not in show version output
                print(f"Command not supported on {ip_address}")

            # Get netconf verification
            netconf = net_connect.send_command(
                "show running-config | include netconf",
                expect_string=current_prompt,
                read_timeout=180,
            )

            # Get MPLS in description
            int_desc_mpls = net_connect.send_command(
                "show inter description | include MPLS",
                expect_string=current_prompt,
                read_timeout=180,
            )
            interface_mpls = []
            int_description = []
            for line in int_desc_mpls.splitlines():
                int = line.split()[0]
                mpls = line.split()[3]
                interface_mpls.append(int)
                int_description.append(mpls)

            # Get loopback in description
            int_loopback = net_connect.send_command(
                "show ip interface brief | include Lo",
                expect_string=current_prompt,
                read_timeout=180,
            )
            loopback = re.match(r"(\S+)\s+(\d+\.\d+\.\d+\.\d+)", int_loopback)
            if loopback:
                loopback = f"{loopback.group(1)} {loopback.group(2)}"
            else:
                loopback = "No Loopback"

            # Get ip tacacs source-interface
            tacacs = net_connect.send_command(
                "show running-config | section aaa",
                expect_string=current_prompt,
                read_timeout=180,
            )
            tacacs_match = (
                re.search(r"ip tacacs source-interface\s+(.*)", tacacs)
                if tacacs
                else None
            )
            tacacs_source = (
                tacacs_match.group(1).strip()
                if tacacs_match
                else "ip tacacs source-interface not found in aaa module"
            )

            # Get show ip interface brief
            int_brief = net_connect.send_command(
                "show ip int brief | exc unassigned",
                expect_string=current_prompt,
                read_timeout=180,
            )
            ip_int_brief = []
            for line in int_brief.splitlines():
                if line.strip() and not line.startswith("Interface"):
                    int_data = line.split()
                    interface = int_data[0]
                    ip_address_vlan = int_data[1]
                    ip_int_brief.append(f"{interface}   {ip_address_vlan}")

            # Get device clock
            time = net_connect.send_command(
                "show clock", expect_string=current_prompt, read_timeout=180
            )

            # Dictionary with data to export
            result = {
                "ip_address": ip_address,
                "expected_hostname": expected_hostname,
                "prompt": current_prompt,
                "jira": jira,
                "project_description": project_description,
                "result_script": "OK",
                "modelo": modelo,
                "serial": serial,
                "software": software,
                "time": time,
                "users": existing_users,
                "loopback": loopback,
                "interface_mpls": interface_mpls,
                "int_description": int_description,
                "int_brief": ip_int_brief,
                "tacacs_source": tacacs_source,
                "snmp_community": snmp,
                "netconf_status": netconf,
                "license_network": network + " " + network_status,
                "license_dna": dna + " " + dna_status,
                "VLANs": vlans_active,
            }

    except NetMikoTimeoutException:
        print(f"Timeout connecting to {ip_address}")
        result["result_script"] = "Error: Timeout"
    except NetMikoAuthenticationException:
        print(f"Authentication failed connecting to {ip_address}")
        result["result_script"] = "Authentication failed"
    except SSHException:
        print(f"SSH might not be enabled: {ip_address}")
        result["result_script"] = "SSH connection failed"
    except Exception as err:
        print(f"Error connecting to {ip_address}: {err}")
        result["result_script"] = f"General {err}"
    with results_lock:
        results.append(result)


# Create a ThreadPoolExecutor to manage threads
with cf.ThreadPoolExecutor() as executor:
    futures = [executor.submit(verify_device, row) for index, row in df.iterrows()]

    # Ensure all threads have completed
    for future in cf.as_completed(futures):
        future.result()

# Create a DataFrame with the results
df = pd.DataFrame(results)

# Save the DataFrame to an Excel file
df.to_excel(output_file, index=False)
pprint(f"Results saved in {output_file}")

# Calculate and display total execution time
end_time = time.time()
elapsed_time = (end_time - start_time) / 60
pprint(f"Total execution time: {elapsed_time:.2f} minutes")
