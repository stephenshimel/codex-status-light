#include <CoreFoundation/CoreFoundation.h>
#include <IOKit/hid/IOHIDManager.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>

enum { REPORT_ID = 0x07, REPORT_LENGTH = 91, SUCCESS = 0x02 };
enum { OK = 0, ERROR = 1, DISCONNECTED = 3 };

static IOReturn set_color(IOHIDDeviceRef device, uint8_t report[REPORT_LENGTH]) {
    IOReturn result = IOHIDDeviceOpen(device, kIOHIDOptionsTypeNone);
    if (result != kIOReturnSuccess) return result;

    result = IOHIDDeviceSetReport(device, kIOHIDReportTypeFeature, REPORT_ID,
                                  report, REPORT_LENGTH);
    if (result == kIOReturnSuccess) {
        uint8_t reply[REPORT_LENGTH] = {0};
        CFIndex length = sizeof(reply);
        usleep(25000);
        result = IOHIDDeviceGetReport(device, kIOHIDReportTypeFeature, REPORT_ID,
                                      reply, &length);
        if (result == kIOReturnSuccess &&
            (length != REPORT_LENGTH || reply[0] != REPORT_ID ||
             reply[1] != SUCCESS || reply[2] != report[2] ||
             reply[7] != report[7] || reply[8] != report[8])) {
            fprintf(stderr, "Unexpected Razer response (%ld bytes, status 0x%02x)\n",
                    (long)length, reply[1]);
            result = kIOReturnIOError;
        }
    }
    IOHIDDeviceClose(device, kIOHIDOptionsTypeNone);
    return result;
}

int main(int argc, char **argv) {
    if (argc != 4) return ERROR;

    // Report ID followed by the Leviathan's 90-byte extended static effect.
    uint8_t report[REPORT_LENGTH] = {
        REPORT_ID, 0, 0x1f, 0, 0, 0, 0x09, 0x0f, 0x02,
        0x01, 0, 0x01, 0, 0, 0x01
    };
    for (int component = 0; component < 3; component++) {
        char *end = NULL;
        long value = strtol(argv[component + 1], &end, 10);
        if (end == argv[component + 1] || *end || value < 0 || value > 255) {
            fprintf(stderr, "RGB values must be between 0 and 255\n");
            return ERROR;
        }
        report[15 + component] = (uint8_t)value;
    }
    for (size_t index = 3; index < 89; index++) report[89] ^= report[index];

    int vendor_id = 0x1532;
    int product_id = 0x054a;
    CFNumberRef vendor = CFNumberCreate(NULL, kCFNumberIntType, &vendor_id);
    CFNumberRef product = CFNumberCreate(NULL, kCFNumberIntType, &product_id);
    const void *keys[] = {CFSTR(kIOHIDVendorIDKey), CFSTR(kIOHIDProductIDKey)};
    const void *values[] = {vendor, product};
    CFDictionaryRef match = CFDictionaryCreate(
        NULL, keys, values, 2, &kCFTypeDictionaryKeyCallBacks,
        &kCFTypeDictionaryValueCallBacks);
    IOHIDManagerRef manager = IOHIDManagerCreate(NULL, kIOHIDOptionsTypeNone);
    IOHIDManagerSetDeviceMatching(manager, match);
    CFSetRef devices = IOHIDManagerCopyDevices(manager);
    CFIndex count = devices ? CFSetGetCount(devices) : 0;
    int status = DISCONNECTED;

    if (count) {
        const void **entries = calloc((size_t)count, sizeof(*entries));
        if (entries) {
            CFSetGetValues(devices, entries);
            status = OK;
            for (CFIndex index = 0; index < count; index++) {
                IOReturn result = set_color((IOHIDDeviceRef)entries[index], report);
                if (result != kIOReturnSuccess) {
                    fprintf(stderr, "Razer HID I/O returned 0x%08x\n", result);
                    status = ERROR;
                }
            }
            free(entries);
        } else {
            status = ERROR;
        }
    }

    if (devices) CFRelease(devices);
    CFRelease(manager);
    CFRelease(match);
    CFRelease(product);
    CFRelease(vendor);
    return status;
}
