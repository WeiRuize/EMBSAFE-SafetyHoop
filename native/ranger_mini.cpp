#include <chrono>
#include <cstdio>
#include <cstring>
#include <thread>

#include <linux/can/raw.h>
#include <net/if.h>
#include <poll.h>
#include <sys/socket.h>
#include <unistd.h>

#include "protocol_v2/agilex_msg_parser_v2.h"
#include "protocol_v2/agilex_protocol_v2.h"

using namespace std::chrono;

int main(int argc, char **argv) {
    if (argc != 3 || (std::strcmp(argv[1], "feedback") && std::strcmp(argv[1], "stop"))) {
        std::fprintf(stderr, "Usage: ranger-mini-v3 feedback|stop CAN_INTERFACE\n");
        return 2;
    }
    const bool stop = std::strcmp(argv[1], "stop") == 0;
    const unsigned index = if_nametoindex(argv[2]);
    if (!index) return 3;
    int fd = socket(PF_CAN, SOCK_RAW | SOCK_NONBLOCK, CAN_RAW);
    sockaddr_can addr{};
    addr.can_family = AF_CAN;
    addr.can_ifindex = static_cast<int>(index);
    const canid_t mask = CAN_SFF_MASK | CAN_EFF_FLAG | CAN_RTR_FLAG;
    const can_filter filters[] = {{CAN_MSG_SYSTEM_STATE_ID, mask}, {CAN_MSG_MOTION_STATE_ID, mask}};
    if (fd < 0 || setsockopt(fd, SOL_CAN_RAW, CAN_RAW_FILTER, filters, sizeof(filters)) < 0 ||
        bind(fd, reinterpret_cast<sockaddr *>(&addr), sizeof(addr)) < 0) return 3;

    SystemStateMessage system{};
    MotionStateMessage motion{};
    bool have_system = false, have_motion = false;
    const auto deadline = steady_clock::now() + milliseconds(550);
    while (!(have_system && (stop || have_motion))) {
        const auto wait = duration_cast<milliseconds>(deadline - steady_clock::now()).count();
        pollfd pfd{fd, POLLIN, 0};
        if (wait <= 0 || poll(&pfd, 1, static_cast<int>(wait)) <= 0 || !(pfd.revents & POLLIN)) return 4;
        can_frame frame{};
        AgxMessage message{};
        if (read(fd, &frame, sizeof(frame)) != sizeof(frame) || frame.can_dlc != 8 ||
            !DecodeCanFrameV2(&frame, &message)) continue;
        if (message.type == AgxMsgSystemState) {
            system = message.body.system_state_msg;
            have_system = true;
        } else if (message.type == AgxMsgMotionState) {
            motion = message.body.motion_state_msg;
            have_motion = true;
        }
    }
    if (!stop) {
        std::printf("{\"control_mode\":%d,\"vehicle_state\":%d,\"battery_v\":%.1f,"
                    "\"error_code\":%u,\"linear_m_s\":%.3f,\"lateral_m_s\":%.3f,"
                    "\"angular_rad_s\":%.3f,\"steering_rad\":%.3f}\n",
                    int(system.control_mode), int(system.vehicle_state), system.battery_voltage,
                    unsigned(system.error_code), motion.linear_velocity, motion.lateral_velocity,
                    motion.angular_velocity, motion.steering_angle);
        return 0;
    }
    if (system.control_mode != CONTROL_MODE_CAN) return 5;
    AgxMessage zero{};
    zero.type = AgxMsgMotionCommand;
    can_frame command{};
    if (!EncodeCanFrameV2(&zero, &command)) return 6;
    for (int i = 0; i < 15; ++i) {
        if (write(fd, &command, sizeof(command)) != sizeof(command)) return 6;
        std::this_thread::sleep_for(milliseconds(15));
    }
    return 0;
}
