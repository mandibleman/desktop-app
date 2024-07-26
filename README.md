# Sol Desktop App

This is the desktop app that supports direct file transfer as its primary purpose, but secondarily, affords us some debugging capabilities and potentially firmware flashing down the road (in a pinch). It requres you to plug your Sol Reader into your computer via USB, though there are companions (noted below) that explore BLE connection as well.

## Current features

The app `direct-gui-qt.py` can currently restart the device, get device info, and mirror the display.

Another app `sol-word.py` demonstrates controlling the device via bluetooth (the same way the Sol Mobile app Remote does) and also sends keystrokes to the device via bluetooth. Note that this does not implement auth via pairing so the firmware must have auth disabled for the bluetooth communication to occur. We may wish to have a superuser auth that these things can send to override pairing auth, but we'll need to consider the security ramifications of that. Alternately, we could auth the user in the desktop app by opening up a browser and registering a universal link on each platform so the website can notify the app that the token is ready to be shared. As we don't necesssarily need bluetooth connection now, this is a lower priority.

These are both in prototype form at the moment.

## Commands

On mac, the device enumerates with two ports in `/dev` -- one is `/dev/cu.usbmodemsolreader1` (from hereon referred to as the `COMMAND` port) and the other is `dev/cu.usbmodemsolreader3` (from hereon referred to as the TRANSFER port). The device is always listening for commands on the `COMMAND` port while the other port is reserved for file transfers. The supported commands in the firmware version 1.0.6 are:

`RESTART` Restart the device. When the command is successfully received, the device will respond over serial with `SUCCESS` (though we may consider changing this to respond with an echo of the command).

`PROGRAM` Put the device in programming mode for flashing firmware. It disables logging and initializes JTAG for programming. It does not respond with an ack (though perhaps it should?).

`DEVICE_INFO` returns the serial number, the MAC address, and the free space on the filesystem of the device. The format for the return data over serial is:

`SUCCESS`  
`SERIAL_NUMBER,`
[the actual serial number]
`;`
`MAC_ADDDRESS,`
[the actual mac address]
`;`
`FREE_SPACE,`
[the actual free space]

We likely will want to clean up this aspect of the protocol should we continue using this funcitonality. The direction would probably be to move it to the TRANSFER port where the device sends a `json` file with all the info that the app can use however it sees fit.

`MIRROR` When this is enabled, the device will send `SUCCESS` and then subsequently send the entire framebuffer over serial on each page refresh chunked in 1024 chunks. It sends this on the TRANSFER port. A second `MIRROR` command sent to the device will toggle the mirroring off.

Future:

The next major command to implement is `FILE_TRANSFER` which will initiate a file to be transferred from the app to the device. For debugging puropses we may wish to implement sending and receiving files from the device (for example, if we wish to interrogate `readables.json` from the device easily).


## Command protocol

The current command protocol for each command is described above. However, it's bespoke and clunky. We should move to standardize this protocol as follows:

A command can have 0 or more arguments. The successful send and receive handshake is:

```
TX: COMMAND 
RX: COMMAND
TX: # Args (e.g., 0, 1, 2, 3, 4, 5)
RX: # Args
TX: Arg1
RX: Arg1
TX: Arg2
RX: Arg2
...
```

Once all args have been sent and received successfully, the app (`TX`) can assume the command has been executed or initiated (in the case of file transfers). For example, for `RESTART`:

```
TX: RESTART
RX: RESTART
TX: 0
RX: 0
```

The app knows at this point the device is restarting. We probably also should implement a `VERSION` command that returns the firmware version on the device so we can use that as a map to the current protocol that is implemented on the device.

## Error handling

If at any point in the handshake, the device sends back `ERROR`, the app should assume that none of the command has been processed and should start over from the top level command.

Additionally, the app should implement a timeout when waiting for a response from the device. If the device does not respond within 3(?) seconds, it should be assumed an error has occured with the command. On the device, we will attempt to do similar error checking and in the case where an error state happens, the device will restart to try to remediate the problem. The device will also implement a timeout such that if it expects to get more information from the app (e.g., an argument, or its own ack in the handshake), it will send `ERROR` if it doesn't receive a response in time.


## File transfer

The app is responsible for processing EPUBs before sending them to the device.

A note on processing EPUBs. From an architecutre standpoint, since we will now be processing EPUBs on the server as well as in the desktop app, we recognize that there will be two codebases doing processing. Rather than try to consolidate the codebases into one, given how small and light the processing code is, we'll simply duplicate it and not worry if they get out of sync slightly, as long as both on the cloud and on the desktop app, we verify that the proccessed EPUBs are valid. One way to mitigate potential errors and for tracking puropses is to add a `processed_by` field to the entry in the `readables.json` that includes whether the desktop app did the processing or the cloud did. We may also include a version of the app in case we need to track down a problem with a processed epub. 

The app is responsible for all the same things the cloud is in processing an epub and sending it to the device. This means it should not only process the EPUB, but it should generate a `json` entry that can be added to the `readables.json` file. In addition to the usual descriptors found in that file, an entry indiciating `local` should be included so the device knows the file was directly upoaded and wasn't synced from the cloud. At this time, we will not sync `local` EPUBs back to the cloud but we should still do all the telemetry. On the device, we'll provide an option to turn off reading telemetry generally (but probably not with the granulatity of `local` versus `cloud`).


## Transfer Protocol

The single argument indicates whether we are sending or receiving a file. 

on the `COMMAND` port:

```
TX: FILE_TRANSFER
RX: FILE_TRANSFER
TX: 1
RX: 1
TX: [SEND|RECEIVE]
RX: [SEND|RECEIVE]
```

For `RECEIVE`, the communication continues as follows

```
TX: [full path to filename on device filesystem]
RX: [full path to filename on device filesystem]
RX: [filesize in bytes]
TX: [filesize in bytes]
RX: [checksum]
TX: [checksum]
```

Note that the app will expect to receive the filesize in bytes after the device acknowledges the filename followed by the checksum. If the file isn't found, the device will send back `ERROR`. At this point, we won't worry about error codes, but we could easily add that in the future as an arg that is always passed back when an error occurs. The file transfer will then commence on the `TRANSFER` port.

```
RX: [file chunk 1]
RX: [file chunk 2]
RX: [file chunk 3]
...
```

Note that we will always chunk the file and the chunk size will be 1024. Note, we also chunk the stream that comes from the `MIRROR` command similarly. We may add dynamic chunk sizes down the road that the device and app can negotiate via handshake, but that seems unnecessary now.

In our testing, we're getting ~50k/second transfer speed. We'd like to verify that the connection is still solid every ~500ms in case an interruption occurs. So for transfers more than 25k, every 25 chunks, we require an ack on the `COMMAND` port that the connection is still live. The ack looks like this:

```
TX: [CONTINUE|CANCEL]
RX: [CONTINUE|CANCEL]
```

Either side can send a `CANCEL` at this point to stop the transfer. If a transfer is stopped, the both app and device should assume it must be started again from the top level command. If both app and device send `CONTINUE` then the next 25k chunks will be sent. Note that for the last set of chunks (25 or fewer), there will not be an ack -- just the following end of file ack.

One the file has been recevied, the app will check the received file's checksum against the checksum provided in the handshake. If it's the same, the app will respond on the `COMMAND` port:

```
TX: [full path to filename on device filesystem]
```

And if it's different:

```
TX: ERROR
```

For `SEND`, the communication is similar to `RECEIVE` but in reverse and with two files instead of one because we need the `json` entry as well as the EPUB. This is the handshake after the `SEND` ack.

```
TX: [json entry file size]
RX: [json entry file size]
TX: [json entry checksum]
RX: [json entry checksum]
TX: [full path to filename for where to store EPUB on device]
RX: [full path to filename for where to store EPUB on device]
TX: [EPUB file size]
RX: [EPUB file size]
TX: [EPUB checksum]
RX: [EPUB checksum]
```

Once the app receives the last confirmation, the transfer of the two files will commence on the `TRANSFER` port:

```
TX: [json chunk 1]
TX: [json chunk 2]
...
```

After the json file is sent, the app will wait for an ack from the device on the `COMMAND` port. The device will do a checksum validation of the `json` entry before sending the following ack:

```
RX: JSON_RECEIVED
```

`json` data should not be 25k. So there won't be any need for the `CONTINUE`/`CANCEL` acks for that part. After the `JSON_RECEIVED` ack, the app can proceed to sending the EPUB on the `TRANSFER` port:

```
TX: [EPUB chunk 1]
TX: [EPUB chunk 2]
...
```

Similar to the `RECEIVE` protocol, after 25 chunks, there will be a handshake to continue the transfer or cancel. But in this case, the device will initiate the handshake on the `COMMAND` port:

```
RX: [CONTINUE|CANCEL]
TX: [CONTINUE|CANCEL]
RX: [CONTINUE|CANCEL]
```

After the device receives the `CONTINUE` ack from the app, the app responds and the device has one more ack before the transfer continues. This is to keep continuity from other commands where before the app starts sending, it receieves the go-ahead from the device as the last part of the handshake. This might be overkill, but seems more intuitive than having this be the one exception to the other cases. Once the entire EPUB is sent, the device will perform a checksum and verify the checksum is correct. If it's incorrect, the device will send `ERROR`. The app will wait for an ack from the device on the `COMMAND` port:

```
RX: [full path to filename for where to store EPUB on device]
```

When the app receives the filename, it knows the file has been successfully transferred to the device.

