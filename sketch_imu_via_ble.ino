#include <ArduinoBLE.h>
#include <Arduino_BMI270_BMM150.h>

BLEService imuService("1c043390-a0a0-43e4-ad52-ee0e655d08c8");                              // Custom BLE service
BLECharacteristic imuChar("1c043390-a0a0-43e4-ad52-ee0e655d08c9", BLERead | BLENotify, 50); // BLE characteristic

void setup()
{
  Serial.begin(9600);
  // while (!Serial);

  if (!BLE.begin())
  {
    Serial.println("BLE init failed!");
    while (1)
      ;
  }

  BLE.setLocalName("Nano33BLE");
  BLE.setAdvertisedService(imuService);
  imuService.addCharacteristic(imuChar);
  BLE.addService(imuService);
  imuChar.writeValue("IMU Ready");
  BLE.advertise();

  if (!IMU.begin())
  {
    Serial.println("IMU init failed!");
    while (1)
      ;
  }

  Serial.println("Nano33BLE is advertising...");
}

void loop()
{
  float ax, ay, az, gx, gy, gz;
  char buffer[50];
  if (IMU.accelerationAvailable() && IMU.gyroscopeAvailable())
  {
    IMU.readAcceleration(ax, ay, az);
    IMU.readGyroscope(gx, gy, gz);
    snprintf(buffer, sizeof(buffer), "A:%.2f,%.2f,%.2f G:%.2f,%.2f,%.2f", ax, ay, az, gx, gy, gz);
    Serial.println(buffer);
  }
  BLEDevice central = BLE.central();
  if (central)
  {
      if (central.connected())
      {
        imuChar.writeValue(buffer);
      }
  }
  delay(100);
}