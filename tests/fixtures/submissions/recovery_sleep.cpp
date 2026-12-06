// Keep a correct test point running long enough to inject a local process fault.
#include <chrono>
#include <iostream>
#include <thread>

int main() {
    long long a, b;
    if (!(std::cin >> a >> b)) return 0;
    std::this_thread::sleep_for(std::chrono::milliseconds(1200));
    std::cout << a + b << '\n';
}
