import asyncio
from bleak import BleakClient, BleakScanner
import matplotlib.pyplot as plt
from collections import deque
import re
import csv
from datetime import datetime
import msvcrt
import socket
import aiofiles
import aiofiles.os

### fix "bleak.exc.BleakError: Thread is configured for Windows GUI but callbacks are not working." 
### ref: https://github.com/hbldh/bleak/blob/develop/docs/troubleshooting.rst#not-working-when-threading-model-is-sta

try:
    from bleak.backends.winrt.util import allow_sta
    # tell Bleak we are using a graphical user interface that has been properly
    # configured to work with asyncio
    allow_sta()
except ImportError:
    # other OSes and older versions of Bleak will raise ImportError which we
    # can safely ignore
    pass

IMU_SERVICE_UUID = "1c043390-a0a0-43e4-ad52-ee0e655d08c8"
IMU_CHAR_UUID = "1c043390-a0a0-43e4-ad52-ee0e655d08c9"
DEVICE_NAME = "Nano33BLE"

# Buffers for plotting
buffer_size = 100
ax_buf = deque([0]*buffer_size, maxlen=buffer_size)
ay_buf = deque([0]*buffer_size, maxlen=buffer_size)
az_buf = deque([0]*buffer_size, maxlen=buffer_size)
gx_buf = deque([0]*buffer_size, maxlen=buffer_size)
gy_buf = deque([0]*buffer_size, maxlen=buffer_size)
gz_buf = deque([0]*buffer_size, maxlen=buffer_size)

# Regex to extract float values
pattern = re.compile(r"A:(-?\d+\.\d+),(-?\d+\.\d+),(-?\d+\.\d+) G:(-?\d+\.\d+),(-?\d+\.\d+),(-?\d+\.\d+)")

# Recording state
recording = False
csv_file = None
csv_writer = None
csv_queue = asyncio.Queue()  # Queue for async CSV writing

# Plot setup
plt.ion()
fig, (acc_plot, gyro_plot) = plt.subplots(2, 1, figsize=(10, 6))

# add auto scale for y axis
acc_plot.autoscale(enable=True, axis='y', tight=True)
gyro_plot.autoscale(enable=True, axis='y', tight=True)

acc_lines = acc_plot.plot([], [], label='ax')[0], acc_plot.plot([], [], label='ay')[0], acc_plot.plot([], [], label='az')[0]
gyro_lines = gyro_plot.plot([], [], label='gx')[0], gyro_plot.plot([], [], label='gy')[0], gyro_plot.plot([], [], label='gz')[0]
acc_plot.set_title("Accelerometer")
gyro_plot.set_title("Gyroscope")
for ax in [acc_plot, gyro_plot]:
    #ax.set_ylim(-5, 5)
    ax.legend()

# Flag to control plot updates
plot_update_needed = False

def update_plot():
    """Update the plot with current buffer data"""
    global plot_update_needed
    x = list(range(len(ax_buf)))
    for buf, line in zip([ax_buf, ay_buf, az_buf], acc_lines):
        line.set_data(x, list(buf))
    for buf, line in zip([gx_buf, gy_buf, gz_buf], gyro_lines):
        line.set_data(x, list(buf))
    for ax in [acc_plot, gyro_plot]:
        ax.set_xlim(0, buffer_size)
        ax.relim()              # Recalculate limits
        ax.autoscale_view()     # Autoscale to new limits
    plt.pause(0.001)  # Reduced pause time
    plot_update_needed = False

async def async_csv_writer():
    """Background task to write CSV data asynchronously"""
    global csv_file, csv_writer
    while True:
        try:
            # Wait for data with timeout
            data = await asyncio.wait_for(csv_queue.get(), timeout=1.0)
            if data is None:  # Shutdown signal
                break
            
            if csv_file:
                await csv_file.write(data)
                await csv_file.flush()
        except asyncio.TimeoutError:
            continue
        except Exception as e:
            print(f"CSV write error: {e}")

async def plot_updater():
    """Background task to update plots periodically"""
    global plot_update_needed
    while True:
        await asyncio.sleep(0.05)  # Update plot every 50ms (20 FPS)
        if plot_update_needed:
            update_plot()

def start_recording():
    global recording, csv_file, csv_writer
    if not recording:
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        filename = f"imu_data_{timestamp}.csv"
        # Note: csv_file will be opened in async_csv_writer task
        recording = True
        print(f"Recording started. Data will be saved to {filename}")
        print("Press any key to stop recording...")
        # Store filename for async writer
        asyncio.create_task(open_csv_file(filename))

async def open_csv_file(filename):
    """Open CSV file asynchronously"""
    global csv_file, csv_writer
    csv_file = await aiofiles.open(filename, 'w', newline='')
    header = 'timestamp,ax,ay,az,gx,gy,gz\n'
    await csv_file.write(header)
    await csv_file.flush()

def stop_recording():
    global recording, csv_file, csv_writer
    if recording:
        recording = False
        if csv_file:
            asyncio.create_task(close_csv_file())
        print("Recording stopped.")
        print("Press any key to start recording again. Press 'q' to quit.")

async def close_csv_file():
    """Close CSV file asynchronously"""
    global csv_file
    if csv_file:
        await csv_file.close()
        csv_file = None

def toggle_recording():
    global recording
    if recording:
        stop_recording()
    else:
        start_recording()

async def main():
    print("Scanning for BLE devices...")
    nano = None
    while not nano:
        devices = await BleakScanner.discover()
        nano = None
        devices = [d for d in devices if d.name is not None]
        for d in devices:
            print(f"Found device: {d.name}, {d.address}")
            if DEVICE_NAME == d.name:
                nano = d
                break

        if not nano:
            print(f"{DEVICE_NAME} not found.")
        else:
            break

    async with BleakClient(nano.address) as client:
        print(f"Connected to {nano.name}")

        # Start background tasks
        csv_task = asyncio.create_task(async_csv_writer())
        plot_task = asyncio.create_task(plot_updater())

        # --- IMU notifications ---
        def imu_notify_handler(_, data):
            global plot_update_needed
            try:
                decoded = data.decode()
                match = pattern.match(decoded)
                if match:
                    ax, ay, az, gx, gy, gz = map(float, match.groups())
                    ax_buf.append(ax)
                    ay_buf.append(ay)
                    az_buf.append(az)
                    gx_buf.append(gx)
                    gy_buf.append(gy)
                    gz_buf.append(gz)
                    
                    # Mark plot for update (non-blocking)
                    plot_update_needed = True
                    
                    # Queue CSV write (non-blocking)
                    if recording and csv_file:
                        timestamp = datetime.now().isoformat()
                        csv_line = f"{timestamp},{ax},{ay},{az},{gx},{gy},{gz}\n"
                        try:
                            csv_queue.put_nowait(csv_line)
                        except asyncio.QueueFull:
                            print("Warning: CSV queue full, dropping data point")
            except Exception as e:
                print("Parse error:", e)

        await client.start_notify(IMU_CHAR_UUID, imu_notify_handler)
        print("Press any key to start/stop recording. Press 'q' to quit.")
        
        async def check_keyboard():
            """Check for keyboard input in a non-blocking way"""
            while True:
                await asyncio.sleep(0.1)  # Check every 100ms
                if msvcrt.kbhit():
                    try:
                        key = msvcrt.getch().decode('utf-8').lower()
                        if key == 'q':
                            print("\nQuitting...")
                            if recording:
                                stop_recording()
                            # Signal CSV writer to shutdown
                            await csv_queue.put(None)
                            return True
                        else:
                            toggle_recording()
                    except (UnicodeDecodeError, AttributeError):
                        # Handle special keys or encoding issues
                        msvcrt.getch()  # Consume the key
                        toggle_recording()
        
        try:
            await check_keyboard()
        except KeyboardInterrupt:
            print("\nInterrupted by user")
        finally:
            await client.stop_notify(IMU_CHAR_UUID)
            if recording:
                stop_recording()
            # Cleanup background tasks
            await csv_queue.put(None)
            csv_task.cancel()
            plot_task.cancel()
            try:
                await csv_task
            except asyncio.CancelledError:
                pass
            try:
                await plot_task
            except asyncio.CancelledError:
                pass

asyncio.run(main())