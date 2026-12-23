import math
import random

def sigmoid(x):
    return 1 / (1 + math.exp(-x))

def sigmoid_derivative(x):
    s = sigmoid(x)
    return s * (1 - s)

class NeuralNetwork:
    def __init__(self, input_size, hidden_size, output_size):
        self.input_size = input_size
        self.hidden_size = hidden_size
        self.output_size = output_size

        # Initialize weights randomly
        self.weights_ih = [[random.uniform(-1, 1) for _ in range(input_size)]
                            for _ in range(hidden_size)]
        self.weights_ho = [[random.uniform(-1, 1) for _ in range(hidden_size)]
                            for _ in range(output_size)]

        # Initialize biases
        self.bias_h = [random.uniform(-1, 1) for _ in range(hidden_size)]
        self.bias_o = [random.uniform(-1, 1) for _ in range(output_size)]

    def forward(self, inputs):
        # Hidden layer
        hidden_outputs = []
        for i in range(self.hidden_size):
            sum_val = self.bias_h[i]
            for j in range(self.input_size):
                sum_val += inputs[j] * self.weights_ih[i][j]
            hidden_outputs.append(sigmoid(sum_val))

        # Output layer
        final_outputs = []
        for i in range(self.output_size):
            sum_val = self.bias_o[i]
            for j in range(self.hidden_size):
                sum_val += hidden_outputs[j] * self.weights_ho[i][j]
            final_outputs.append(sigmoid(sum_val))

        return hidden_outputs, final_outputs

    def train(self, inputs, targets, learning_rate):
        hidden_outputs, outputs = self.forward(inputs)

        # Calculate output errors
        output_errors = [targets[i] - outputs[i] for i in range(self.output_size)]

        # Backpropagate output errors
        hidden_errors = [0] * self.hidden_size
        for i in range(self.hidden_size):
            error = 0
            for j in range(self.output_size):
                error += output_errors[j] * self.weights_ho[j][i]
            hidden_errors[i] = error

        # Update output weights and biases
        for i in range(self.output_size):
            gradient = output_errors[i] * sigmoid_derivative(outputs[i])
            for j in range(self.hidden_size):
                self.weights_ho[i][j] += learning_rate * gradient * hidden_outputs[j]
            self.bias_o[i] += learning_rate * gradient

        # Update hidden weights and biases
        for i in range(self.hidden_size):
            gradient = hidden_errors[i] * sigmoid_derivative(hidden_outputs[i])
            for j in range(self.input_size):
                self.weights_ih[i][j] += learning_rate * gradient * inputs[j]
            self.bias_h[i] += learning_rate * gradient

    def predict(self, inputs):
        _, outputs = self.forward(inputs)
        return outputs

# Example: XOR problem
def main():
    # XOR truth table
    training_data = [
        ([0, 0], [0]),
        ([0, 1], [1]),
        ([1, 0], [1]),
        ([1, 1], [0])
    ]

    # Create network: 2 inputs, 4 hidden, 1 output
    nn = NeuralNetwork(2, 4, 1)

    # Train the network
    print("Training...")
    for epoch in range(10000):
        for inputs, targets in training_data:
            nn.train(inputs, targets, 0.1)

        if epoch % 2000 == 0:
            # Calculate error
            total_error = 0
            for inputs, targets in training_data:
                _, outputs = nn.forward(inputs)
                total_error += (targets[0] - outputs[0]) ** 2
            print(f"Epoch {epoch}, MSE: {total_error/4:.4f}")

    # Test the network
    print("\nTesting:")
    test_inputs = [[0, 0], [0, 1], [1, 0], [1, 1]]
    for inp in test_inputs:
        prediction = nn.predict(inp)[0]
        print(f"Input: {inp}, Prediction: {prediction:.4f}, Rounded: {round(prediction)}")

if __name__ == "__main__":
    main()
